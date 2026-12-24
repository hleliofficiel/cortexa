import runpy
from pathlib import Path

import pytest

compare = runpy.run_path(str(Path(__file__).resolve().parents[1] / 'scripts/check_releases.py'))['compare']


def release(tag, **flags):
    return {'tag_name': tag, 'prerelease': False, 'draft': False, **flags}


def test_newer_compares_by_number():
    assert 'newer stable release v1.10.0' in compare('v1.9.9', release('v1.10.0'))


def test_equal_and_older():
    assert 'stable tag is v1.9.9' in compare('v1.9.9', release('v1.9.9'))
    assert 'no downgrade' in compare('v1.9.9', release('v1.9.8'))


def test_no_stable_does_not_suggest_an_upgrade():
    assert 'keep existing pin' in compare('v0.8.9', None)


@pytest.mark.parametrize('bad', [dict(release('v2.0.0'), prerelease=True),
                                 dict(release('v2.0.0'), draft=True),
                                 release('v2.0.0-rc.1')])
def test_invalid_or_unstable_releases_are_rejected(bad):
    with pytest.raises(ValueError):
        compare('v1.9.9', bad)
