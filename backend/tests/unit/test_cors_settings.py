import pytest

from sketch2life.infrastructure.config.settings import Settings


def test_cors_origins_default_to_disabled() -> None:
    assert Settings(_env_file=None).parsed_cors_allowed_origins == ()  # type: ignore[call-arg]


def test_cors_origins_are_trimmed_deduplicated_and_normalized() -> None:
    settings = Settings(
        _env_file=None,  # type: ignore[call-arg]
        cors_allowed_origins=(
            " http://localhost:5173/,https://preview.example.test,"
            "https://preview.example.test "
        ),
    )

    assert settings.parsed_cors_allowed_origins == (
        "http://localhost:5173",
        "https://preview.example.test",
    )


@pytest.mark.parametrize(
    "origin",
    [
        "*",
        "preview.example.test",
        "https://preview.example.test/api",
        "https://user:password@preview.example.test",
        "https://preview.example.test?source=test",
    ],
)
def test_cors_origins_refuse_unsafe_or_non_origin_values(origin: str) -> None:
    settings = Settings(_env_file=None, cors_allowed_origins=origin)  # type: ignore[call-arg]

    with pytest.raises(ValueError, match="CORS"):
        settings.parsed_cors_allowed_origins
