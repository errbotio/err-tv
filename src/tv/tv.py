import html
import json
import re
from datetime import date
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from errbot import BotPlugin, botcmd

TVMAZE_BASE_URL = "https://api.tvmaze.com"
DEFAULT_TIMEOUT = 10

SHOW_INFO = """{seriesname}

Status: {status}
Network: {network}
Airs: {airs}
First Aired: {firstaired}
Runtime: {runtime}

Rating: {rating}
Genre: {genre}
Actors: {actors}

{overview}"""

EPISODE_INFO = """{seasonnumber:02d}x{episodenumber:02d} - {episodename}

First Aired: {firstaired}
Rating: {rating}
Runtime: {runtime}

{overview}"""


class TVApiError(Exception):
    """Raised when the TVmaze API cannot be reached or returns an error."""


class ShowNotFoundError(TVApiError):
    """Raised when no TV show matches the search query."""


def strip_html(text: str | None) -> str:
    """Strip HTML tags and decode HTML entities from a TVmaze summary."""
    if not text:
        return "No overview available."
    cleaned = re.sub(r"<[^>]+>", "", text)
    cleaned = html.unescape(cleaned).strip()
    return cleaned or "No overview available."


def format_schedule(schedule: dict | None) -> str:
    """Format a TVmaze schedule object into a readable string."""
    if not schedule:
        return "N/A"
    days = schedule.get("days") or []
    air_time = schedule.get("time") or ""
    if days and air_time:
        return f"{', '.join(days)} at {air_time}"
    if days:
        return ", ".join(days)
    if air_time:
        return air_time
    return "N/A"


def extract_image_url(obj: dict) -> str | None:
    """Return the best available image URL from a TVmaze show or episode object."""
    image = obj.get("image") or {}
    return image.get("original") or image.get("medium")


def format_show(show: dict) -> str:
    """Format a TVmaze show dictionary using SHOW_INFO."""
    network = (show.get("network") or show.get("webChannel") or {}).get("name") or "Unknown"
    runtime_val = show.get("runtime") or show.get("averageRuntime")
    rating_val = (show.get("rating") or {}).get("average")
    cast = (show.get("_embedded") or {}).get("cast") or []
    actor_names = [entry["person"]["name"] for entry in cast if (entry.get("person") or {}).get("name")]
    actors = ", ".join(list(dict.fromkeys(actor_names))[:10]) or "N/A"

    return SHOW_INFO.format(
        seriesname=show.get("name") or "Unknown",
        status=show.get("status") or "Unknown",
        network=network,
        airs=format_schedule(show.get("schedule")),
        firstaired=show.get("premiered") or "Unknown",
        runtime=f"{runtime_val} min" if runtime_val else "Unknown",
        rating=str(rating_val) if rating_val is not None else "N/A",
        genre=", ".join(show.get("genres") or []) or "N/A",
        actors=actors,
        overview=strip_html(show.get("summary")),
    )


def format_episode(episode: dict, *, firstaired: str | None = None, overview: str | None = None) -> str:
    """Format a TVmaze episode dictionary using EPISODE_INFO."""
    rating_val = (episode.get("rating") or {}).get("average")
    runtime_val = episode.get("runtime")

    return EPISODE_INFO.format(
        seasonnumber=episode.get("season") or 0,
        episodenumber=episode.get("number") or 0,
        episodename=episode.get("name") or "TBA",
        firstaired=firstaired if firstaired is not None else (episode.get("airdate") or "TBA"),
        rating=str(rating_val) if rating_val is not None else "N/A",
        runtime=f"{runtime_val} min" if runtime_val else "Unknown",
        overview=overview if overview is not None else strip_html(episode.get("summary")),
    )


def fetch_show(
    query: str,
    *,
    embed: tuple[str, ...] = ("episodes", "cast"),
    timeout: int = DEFAULT_TIMEOUT,
) -> dict:
    """Fetch show metadata from TVmaze's singlesearch endpoint."""
    params: list[tuple[str, str]] = [("q", query)]
    for item in embed:
        params.append(("embed[]", item))
    url = f"{TVMAZE_BASE_URL}/singlesearch/shows?{urlencode(params)}"
    request = Request(url, headers={"Accept": "application/json", "User-Agent": "err-tv/0.1.0"})

    try:
        with urlopen(request, timeout=timeout) as response:
            return json.loads(response.read().decode("utf-8"))
    except HTTPError as exc:
        if exc.code == 404:
            raise ShowNotFoundError(f"Show '{query}' not found.") from exc
        raise TVApiError(f"TVmaze API returned HTTP {exc.code}.") from exc
    except (URLError, TimeoutError, json.JSONDecodeError) as exc:
        raise TVApiError(f"Could not fetch TV show info: {exc}") from exc


class TV(BotPlugin):
    """Shows info about your favorite shows (powered by TVmaze)."""

    def _send_image(self, mess, obj: dict) -> None:
        image_url = extract_image_url(obj)
        if image_url:
            self.send(mess.frm, image_url, in_reply_to=mess)

    @botcmd
    def tv_info(self, mess, args):
        """Shows the info for the given TV show.

        Example: !tv info breaking bad
        """
        query = args.strip()
        if not query:
            return "Am I supposed to guess the show?..."
        try:
            show = fetch_show(query, embed=("cast",))
        except TVApiError as exc:
            return str(exc)

        self._send_image(mess, show)
        return format_show(show)

    @botcmd
    def tv_next(self, mess, args):
        """Shows when to expect the next episode of the given show.

        Example: !tv next breaking bad
        """
        query = args.strip()
        if not query:
            return "Am I supposed to guess the show?..."
        try:
            show = fetch_show(query, embed=("episodes", "cast"))
        except TVApiError as exc:
            return str(exc)

        today = date.today()
        episodes = (show.get("_embedded") or {}).get("episodes") or []
        for episode in episodes:
            airdate_str = episode.get("airdate")
            if not airdate_str:
                continue
            try:
                firstaired = date.fromisoformat(airdate_str)
            except ValueError:
                continue
            if firstaired >= today:
                days = (firstaired - today).days
                if days == 0:
                    when = "it's today!"
                else:
                    unit = "day" if days == 1 else "days"
                    when = f"in {days} {unit}"
                return format_episode(
                    episode,
                    firstaired=f"{when} ({firstaired.isoformat()})",
                    overview="[ZAPPED BY ANTI-SPOILER !]",
                )

        self._send_image(mess, show)
        return format_show(show)

    @botcmd
    def tv_seasons(self, mess, args):
        """List the seasons of the given show.

        Example: !tv seasons breaking bad
        """
        query = args.strip()
        if not query:
            return "Am I supposed to guess the show?..."
        try:
            show = fetch_show(query, embed=("episodes",))
        except TVApiError as exc:
            return str(exc)

        episodes = (show.get("_embedded") or {}).get("episodes") or []
        seasons = sorted({ep["season"] for ep in episodes if ep.get("season") is not None})
        if not seasons:
            return f"No seasons found for {show.get('name', query)}."
        return "List of the seasons:\n" + "\n".join(f"Season {season}" for season in seasons)

    @botcmd(split_args_with=" ")
    def tv_season(self, mess, args):
        """List the episodes of the given season.

        Example: !tv season 3 breaking bad
        """
        if len(args) < 2 or not args[0].isdigit() or not " ".join(args[1:]).strip():
            return "the syntax is !tv season # name"

        season_number = int(args[0])
        name = " ".join(args[1:]).strip()
        try:
            show = fetch_show(name, embed=("episodes",))
        except TVApiError as exc:
            return str(exc)

        episodes = (show.get("_embedded") or {}).get("episodes") or []
        season_episodes = [ep for ep in episodes if ep.get("season") == season_number]
        if not season_episodes:
            return "invalid season number"

        lines = [
            f"{season_number:02d}x{(ep.get('number') or 0):02d}"
            f" [{ep.get('airdate') or 'TBA'}] {ep.get('name') or 'TBA'}"
            for ep in season_episodes
        ]
        return f"List of the episodes of season {season_number:02d}:\n" + "\n".join(lines)

    @botcmd(split_args_with=" ")
    def tv_episode(self, mess, args):
        """Show details for a specific episode.

        Example: !tv episode 01x03 breaking bad
        """
        if len(args) < 2 or not " ".join(args[1:]).strip():
            return "the syntax is !tv episode ssxee name"

        parts = args[0].lower().split("x")
        if len(parts) != 2 or not parts[0].isdigit() or not parts[1].isdigit():
            return "the episode syntax is ssxee with ss = season and ee = episode"

        season_number, episode_number = int(parts[0]), int(parts[1])
        name = " ".join(args[1:]).strip()
        try:
            show = fetch_show(name, embed=("episodes",))
        except TVApiError as exc:
            return str(exc)

        episodes = (show.get("_embedded") or {}).get("episodes") or []
        season_episodes = [ep for ep in episodes if ep.get("season") == season_number]
        if not season_episodes:
            return "invalid season number"

        episode = next((ep for ep in season_episodes if ep.get("number") == episode_number), None)
        if episode is None:
            return "invalid episode number"

        self._send_image(mess, episode)
        return format_episode(episode)
