from redis.asyncio import Redis

CONNECT_TIMEOUT = 10
HEALTH_CHECK_INTERVAL = 30


def create_redis(url: str) -> Redis:
    return Redis.from_url(
        url,
        socket_timeout=None,
        socket_connect_timeout=CONNECT_TIMEOUT,
        socket_keepalive=True,
        health_check_interval=HEALTH_CHECK_INTERVAL,
    )
