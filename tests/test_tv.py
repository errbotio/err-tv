import importlib.metadata
import io
import json
import sys
from datetime import date, timedelta
from pathlib import Path
from unittest.mock import MagicMock, patch
from urllib.error import HTTPError, URLError

import pytest
from errbot.utils import entry_point_plugins, find_roots

from tv.tv import (
    ShowNotFoundError,
    TVApiError,
    extract_image_url,
    fetch_show,
    format_episode,
    format_schedule,
    format_show,
    strip_html,
)

pytest_plugins = ["errbot.backends.test"]


def _sample_show(*, episodes: list[dict] | None = None, include_image: bool = True) -> dict:
    return {
        "id": 169,
        "name": "Breaking Bad",
        "status": "Ended",
        "runtime": 60,
        "premiered": "2008-01-20",
        "schedule": {"time": "22:00", "days": ["Sunday"]},
        "rating": {"average": 9.3},
        "genres": ["Drama", "Crime", "Thriller"],
        "network": {"id": 20, "name": "AMC"},
        "webChannel": None,
        "image": (
            {
                "medium": "https://static.tvmaze.com/uploads/images/medium_portrait/0/2400.jpg",
                "original": "https://static.tvmaze.com/uploads/images/original_untouched/0/2400.jpg",
            }
            if include_image
            else None
        ),
        "summary": "<p><b>Breaking Bad</b> follows Walter White &amp; Jesse Pinkman.</p>",
        "_embedded": {
            "cast": [
                {"person": {"name": "Bryan Cranston"}},
                {"person": {"name": "Aaron Paul"}},
                {"person": {"name": "Bryan Cranston"}},
            ],
            "episodes": episodes
            if episodes is not None
            else [
                {
                    "id": 12192,
                    "name": "Pilot",
                    "season": 1,
                    "number": 1,
                    "airdate": "2008-01-20",
                    "runtime": 60,
                    "rating": {"average": 8.9},
                    "image": {"original": "https://static.tvmaze.com/uploads/images/original_untouched/1/pilot.jpg"},
                    "summary": "<p>A chemistry teacher gets a diagnosis.</p>",
                },
                {
                    "id": 12193,
                    "name": "Cat's in the Bag...",
                    "season": 1,
                    "number": 2,
                    "airdate": "2008-01-27",
                    "runtime": 60,
                    "rating": {"average": 8.5},
                    "image": {"medium": "https://static.tvmaze.com/uploads/images/medium_landscape/1/ep2.jpg"},
                    "summary": "<p>Walt and Jesse deal with the aftermath.</p>",
                },
                {
                    "id": 12200,
                    "name": "Seven Thirty-Seven",
                    "season": 2,
                    "number": 1,
                    "airdate": "2009-03-08",
                    "runtime": 60,
                    "rating": {"average": 8.6},
                    "image": None,
                    "summary": None,
                },
            ],
        },
    }


class TestPackaging:
    def test_entry_point_registered(self):
        eps = importlib.metadata.entry_points(group="errbot.plugins")
        names = [ep.name for ep in eps]
        assert "tv" in names

        ep = next(ep for ep in eps if ep.name == "tv")
        plugin_cls = ep.load()
        assert plugin_cls.__name__ == "TV"

    def test_entry_point_discovers_plug_file(self):
        paths = entry_point_plugins("errbot.plugins")
        plug_files = [Path(p) / "tv.plug" for p in paths if (Path(p) / "tv.plug").exists()]
        assert plug_files, "Expected tv.plug to be discoverable via errbot.plugins entry point"

    def test_repo_root_discovers_plug_file(self):
        repo_root = Path(__file__).resolve().parent.parent
        roots = find_roots(str(repo_root))
        expected = str(repo_root / "src" / "tv")
        assert expected in roots


class TestHelpers:
    @pytest.mark.parametrize(
        ("raw", "expected"),
        [
            ("<p>Hello <b>world</b> &amp; friends</p>", "Hello world & friends"),
            (None, "No overview available."),
            ("", "No overview available."),
            ("   <p>   </p>  ", "No overview available."),
        ],
    )
    def test_strip_html(self, raw, expected):
        assert strip_html(raw) == expected

    @pytest.mark.parametrize(
        ("schedule", "expected"),
        [
            ({"days": ["Sunday", "Wednesday"], "time": "21:00"}, "Sunday, Wednesday at 21:00"),
            ({"days": ["Friday"], "time": ""}, "Friday"),
            ({"days": [], "time": "20:00"}, "20:00"),
            ({"days": [], "time": ""}, "N/A"),
            (None, "N/A"),
        ],
    )
    def test_format_schedule(self, schedule, expected):
        assert format_schedule(schedule) == expected

    def test_extract_image_url(self):
        assert extract_image_url({"image": {"original": "https://orig", "medium": "https://med"}}) == "https://orig"
        assert extract_image_url({"image": {"medium": "https://med"}}) == "https://med"
        assert extract_image_url({"image": None}) is None
        assert extract_image_url({}) is None

    def test_format_show_and_webchannel_fallback(self):
        show = _sample_show()
        formatted = format_show(show)
        assert "Breaking Bad" in formatted
        assert "Status: Ended" in formatted
        assert "Network: AMC" in formatted
        assert "Airs: Sunday at 22:00" in formatted
        assert "Runtime: 60 min" in formatted
        assert "Rating: 9.3" in formatted
        assert "Genre: Drama, Crime, Thriller" in formatted
        assert "Actors: Bryan Cranston, Aaron Paul" in formatted
        assert "Breaking Bad follows Walter White & Jesse Pinkman." in formatted

        streaming_show = {
            "name": "Stranger Things",
            "network": None,
            "webChannel": {"name": "Netflix"},
            "averageRuntime": 55,
            "rating": {"average": None},
            "genres": [],
            "summary": None,
        }
        streaming_formatted = format_show(streaming_show)
        assert "Network: Netflix" in streaming_formatted
        assert "Runtime: 55 min" in streaming_formatted
        assert "Rating: N/A" in streaming_formatted
        assert "No overview available." in streaming_formatted

    def test_format_episode(self):
        episode = _sample_show()["_embedded"]["episodes"][0]
        formatted = format_episode(episode)
        assert "01x01 - Pilot" in formatted
        assert "First Aired: 2008-01-20" in formatted
        assert "Rating: 8.9" in formatted
        assert "Runtime: 60 min" in formatted
        assert "A chemistry teacher gets a diagnosis." in formatted

    def test_fetch_show_success(self):
        payload = json.dumps({"name": "Breaking Bad"}).encode("utf-8")
        mock_response = MagicMock()
        mock_response.read.return_value = payload
        mock_response.__enter__.return_value = mock_response

        with patch("tv.tv.urlopen", return_value=mock_response) as mock_urlopen:
            result = fetch_show("breaking bad", embed=("episodes", "cast"))

        assert result == {"name": "Breaking Bad"}
        req = mock_urlopen.call_args[0][0]
        assert "q=breaking+bad" in req.full_url
        assert "embed%5B%5D=episodes" in req.full_url
        assert "embed%5B%5D=cast" in req.full_url

    def test_fetch_show_not_found(self):
        err = HTTPError("https://api.tvmaze.com/singlesearch/shows", 404, "Not Found", {}, io.BytesIO(b""))
        with patch("tv.tv.urlopen", side_effect=err):
            with pytest.raises(ShowNotFoundError, match="Show 'nonexistent' not found."):
                fetch_show("nonexistent")

    def test_fetch_show_http_error(self):
        err = HTTPError("https://api.tvmaze.com/singlesearch/shows", 503, "Service Unavailable", {}, io.BytesIO(b""))
        with patch("tv.tv.urlopen", side_effect=err):
            with pytest.raises(TVApiError, match="HTTP 503"):
                fetch_show("breaking bad")

    def test_fetch_show_network_error(self):
        with patch("tv.tv.urlopen", side_effect=URLError("connection refused")):
            with pytest.raises(TVApiError, match="Could not fetch TV show info"):
                fetch_show("breaking bad")


class TestTVCommands:
    def _plugin_module(self, testbot):
        plugin = testbot.bot.plugin_manager.plugins["TV"]
        return plugin, sys.modules[plugin.__class__.__module__]

    def test_plugin_loads_and_shows_in_status(self, testbot):
        testbot.push_message("!status plugins")
        assert "TV" in testbot.pop_message()

    def test_tv_info_missing_args(self, testbot):
        testbot.push_message("!tv info")
        assert "Am I supposed to guess the show?..." in testbot.pop_message()

    def test_tv_info_success(self, testbot):
        _, mod = self._plugin_module(testbot)
        show = _sample_show()
        with patch.object(mod, "fetch_show", return_value=show) as mock_fetch:
            testbot.push_message("!tv info breaking bad")
            banner_msg = testbot.pop_message()
            info_msg = testbot.pop_message()

        mock_fetch.assert_called_once_with("breaking bad", embed=("cast",))
        assert "https://static.tvmaze.com/uploads/images/original_untouched/0/2400.jpg" in banner_msg
        assert "Breaking Bad" in info_msg
        assert "Network: AMC" in info_msg
        assert "Actors: Bryan Cranston, Aaron Paul" in info_msg

    def test_tv_info_not_found(self, testbot):
        _, mod = self._plugin_module(testbot)
        with patch.object(mod, "fetch_show", side_effect=mod.ShowNotFoundError("Show 'unknown' not found.")):
            testbot.push_message("!tv info unknown")
            response = testbot.pop_message()
        assert "Show 'unknown' not found." in response

    def test_tv_next_missing_args(self, testbot):
        testbot.push_message("!tv next")
        assert "Am I supposed to guess the show?..." in testbot.pop_message()

    def test_tv_next_upcoming_episode(self, testbot):
        _, mod = self._plugin_module(testbot)
        past = (date.today() - timedelta(days=7)).isoformat()
        upcoming = (date.today() + timedelta(days=5)).isoformat()
        show = _sample_show(
            episodes=[
                {"season": 1, "number": 1, "name": "Old Ep", "airdate": past, "runtime": 45, "summary": "<p>Past</p>"},
                {
                    "season": 1,
                    "number": 2,
                    "name": "Future Ep",
                    "airdate": upcoming,
                    "runtime": 45,
                    "rating": {"average": None},
                    "summary": "<p>Big twist!</p>",
                },
            ]
        )
        with patch.object(mod, "fetch_show", return_value=show):
            testbot.push_message("!tv next future show")
            response = testbot.pop_message()

        assert "01x02 - Future Ep" in response
        assert f"in 5 days ({upcoming})" in response
        assert "[ZAPPED BY ANTI-SPOILER !]" in response
        assert "Big twist!" not in response

    def test_tv_next_episode_today(self, testbot):
        _, mod = self._plugin_module(testbot)
        today_str = date.today().isoformat()
        show = _sample_show(
            episodes=[
                {
                    "season": 3,
                    "number": 4,
                    "name": "Today Ep",
                    "airdate": today_str,
                    "runtime": 60,
                    "summary": "Spoiler",
                }
            ]
        )
        with patch.object(mod, "fetch_show", return_value=show):
            testbot.push_message("!tv next today show")
            response = testbot.pop_message()

        assert "03x04 - Today Ep" in response
        assert f"it's today! ({today_str})" in response
        assert "[ZAPPED BY ANTI-SPOILER !]" in response

    def test_tv_next_no_upcoming_falls_back_to_show_info(self, testbot):
        _, mod = self._plugin_module(testbot)
        show = _sample_show()
        with patch.object(mod, "fetch_show", return_value=show):
            testbot.push_message("!tv next breaking bad")
            banner_msg = testbot.pop_message()
            info_msg = testbot.pop_message()

        assert "2400.jpg" in banner_msg
        assert "Breaking Bad" in info_msg
        assert "Status: Ended" in info_msg

    def test_tv_seasons_missing_args(self, testbot):
        testbot.push_message("!tv seasons")
        assert "Am I supposed to guess the show?..." in testbot.pop_message()

    def test_tv_seasons_lists_seasons(self, testbot):
        _, mod = self._plugin_module(testbot)
        show = _sample_show()
        with patch.object(mod, "fetch_show", return_value=show) as mock_fetch:
            testbot.push_message("!tv seasons breaking bad")
            response = testbot.pop_message()

        mock_fetch.assert_called_once_with("breaking bad", embed=("episodes",))
        assert "List of the seasons:" in response
        assert "Season 1" in response
        assert "Season 2" in response

    def test_tv_seasons_empty(self, testbot):
        _, mod = self._plugin_module(testbot)
        show = _sample_show(episodes=[])
        with patch.object(mod, "fetch_show", return_value=show):
            testbot.push_message("!tv seasons breaking bad")
            response = testbot.pop_message()
        assert "No seasons found for Breaking Bad." in response

    @pytest.mark.parametrize("cmd", ["!tv season", "!tv season 1", "!tv season abc breaking bad"])
    def test_tv_season_invalid_syntax(self, testbot, cmd):
        testbot.push_message(cmd)
        assert "the syntax is !tv season # name" in testbot.pop_message()

    def test_tv_season_lists_episodes(self, testbot):
        _, mod = self._plugin_module(testbot)
        show = _sample_show()
        with patch.object(mod, "fetch_show", return_value=show):
            testbot.push_message("!tv season 1 breaking bad")
            response = testbot.pop_message()

        assert "List of the episodes of season 01:" in response
        assert "01x01 [2008-01-20] Pilot" in response
        assert "01x02 [2008-01-27] Cat's in the Bag..." in response

    def test_tv_season_invalid_season_number(self, testbot):
        _, mod = self._plugin_module(testbot)
        show = _sample_show()
        with patch.object(mod, "fetch_show", return_value=show):
            testbot.push_message("!tv season 99 breaking bad")
            response = testbot.pop_message()
        assert "invalid season number" in response

    @pytest.mark.parametrize(
        ("cmd", "expected"),
        [
            ("!tv episode", "the syntax is !tv episode ssxee name"),
            ("!tv episode 01x01", "the syntax is !tv episode ssxee name"),
            ("!tv episode invalid breaking bad", "the episode syntax is ssxee with ss = season and ee = episode"),
            ("!tv episode 1x2x3 breaking bad", "the episode syntax is ssxee with ss = season and ee = episode"),
            ("!tv episode ax01 breaking bad", "the episode syntax is ssxee with ss = season and ee = episode"),
        ],
    )
    def test_tv_episode_invalid_syntax(self, testbot, cmd, expected):
        testbot.push_message(cmd)
        assert expected in testbot.pop_message()

    def test_tv_episode_success(self, testbot):
        _, mod = self._plugin_module(testbot)
        show = _sample_show()
        with patch.object(mod, "fetch_show", return_value=show):
            testbot.push_message("!tv episode 01X02 breaking bad")
            img_msg = testbot.pop_message()
            ep_msg = testbot.pop_message()

        assert "https://static.tvmaze.com/uploads/images/medium_landscape/1/ep2.jpg" in img_msg
        assert "01x02 - Cat's in the Bag..." in ep_msg
        assert "First Aired: 2008-01-27" in ep_msg
        assert "Walt and Jesse deal with the aftermath." in ep_msg

    def test_tv_episode_invalid_season_and_episode(self, testbot):
        _, mod = self._plugin_module(testbot)
        show = _sample_show()
        with patch.object(mod, "fetch_show", return_value=show):
            testbot.push_message("!tv episode 99x01 breaking bad")
            assert "invalid season number" in testbot.pop_message()

            testbot.push_message("!tv episode 01x99 breaking bad")
            assert "invalid episode number" in testbot.pop_message()
