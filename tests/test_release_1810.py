"""1.81.0: calmer Console pages.

The pages themselves are checked by the Console's own tests (node --test
src/lib/*.test.mjs: endWord, findingTitle, groupEnded and the rest). Here,
the two sentences the server now says in plain words: a smaller cloud type
whose saving can't be priced, and no correlation between groups.
"""
from nomad.console.app.api.routes.cloud_analytics import saving_words
from nomad.dynamics.externality import compute_externalities

from tests.test_dynamics import demo_db  # noqa: F401  (the fixture)


def test_a_priced_saving_is_said_in_dollars():
    assert saving_words(97.92, 67.4) == "Save ~$97.92/week (67%)"


def test_a_saving_that_cant_be_priced_says_its_share_alone():
    words = saving_words(0, 99.2)
    assert words == "About 99% cheaper (its cost isn't recorded here)"
    assert "$0.00" not in words


def test_no_correlation_between_groups_is_said_in_plain_words(demo_db):  # noqa: F811
    result = compute_externalities(demo_db, correlation_threshold=1.01, attribution="membership")
    assert result.edges == []
    assert result.summary == ("No pair of groups where one group's busy hours go with more "
                              "failed jobs in the other's (a correlation of 1.01 or more).")
    assert "externalit" not in result.summary
