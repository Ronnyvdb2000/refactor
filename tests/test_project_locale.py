import pytest
from common.project_locale import require_compatible


def locale():
    return dict(encoding='UTF8',provider='i',locale='en-US',collate='en_US.utf8',
                ctype='en_US.utf8',recorded_version='153.121',actual_version='153.121')


def test_compatible_icu_contract_requires_provider_locale_encoding_and_actual_version():
    expected = locale()
    require_compatible(expected,dict(expected))
    for changed in (dict(provider='c'),dict(locale='nl-BE'),dict(encoding='SQL_ASCII'),
                    dict(recorded_version='153.120',actual_version='153.120')):
        with pytest.raises(ValueError,match='sort contract'):
            require_compatible(expected,{**expected,**changed})


def test_stale_collation_metadata_and_unknown_provider_are_rejected():
    with pytest.raises(ValueError,match='stale'):
        require_compatible(locale(),{**locale(),'actual_version':'153.122'})
    with pytest.raises(ValueError,match='Unsupported'):
        require_compatible(locale(),{**locale(),'provider':'b'})


def test_libc_requires_the_same_sort_and_character_locales():
    expected = dict(encoding='UTF8',provider='c',locale=None,collate='C',ctype='C',
                    recorded_version=None,actual_version=None)
    require_compatible(expected,dict(expected))
    for key in ('collate','ctype'):
        with pytest.raises(ValueError,match='sort contract'):
            require_compatible(expected,{**expected,key:'en_US.utf8'})
