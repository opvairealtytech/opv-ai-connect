"""Run against an already running local backend."""

from http.client import HTTPConnection


def main() -> None:
    from app.core.config import Settings

    settings = Settings()
    connection = HTTPConnection("127.0.0.1", settings.port, timeout=5)
    try:
        for suffix in ("/health", "/health/live"):
            path = settings.api_prefix + suffix
            connection.request("GET", path)
            response = connection.getresponse()
            print(path, response.status, response.read().decode())
            if response.status != 200 or not response.getheader("X-Request-ID"):
                raise SystemExit(1)
    finally:
        connection.close()


if __name__ == "__main__":
    main()
