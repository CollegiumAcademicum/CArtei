"""Feature switches (CARTEI_FEATURES): a part that is off is 404 and linked nowhere."""
import re

import pytest
from django.core.exceptions import ImproperlyConfigured

from app.features import FEATURES, feature_on, parse_features


def test_parse():
    assert parse_features("") == frozenset()
    assert parse_features("all") == frozenset(FEATURES)
    assert parse_features(" ag_selfservice, ag_overview ") == {"ag_selfservice", "ag_overview"}


@pytest.mark.parametrize("raw, named", [("ag_overveiw", "ag_overveiw"), ("deposit", "tenants"), ("tenants", "rooms")])
def test_bad_setting_stops_the_app(raw, named):
    with pytest.raises(ImproperlyConfigured, match=named):
        parse_features(raw)


def test_unknown_name_in_code_is_an_error():
    with pytest.raises(KeyError):
        feature_on("nope")
