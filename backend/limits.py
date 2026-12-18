import os

from fastapi import HTTPException
from redis import Redis
from redis.exceptions import RedisError

cache = Redis.from_url(os.environ["REDIS_URL"], socket_connect_timeout=2, socket_timeout=2)
USER_LIMIT = int(os.getenv("USER_RPM", "60"))
TENANT_LIMIT = int(os.getenv("TENANT_RPM", "600"))

# One atomic window per principal, shared by all their credentials.
WINDOW = """
local count = redis.call('INCR', KEYS[1])
if count == 1 then redis.call('EXPIRE', KEYS[1], 60) end
if count > tonumber(ARGV[1]) then return redis.call('TTL', KEYS[1]) end
return -1
"""


def consume(bucket, limit):
    try:
        retry = cache.eval(WINDOW, 1, "aether:rpm:" + bucket, limit)
    except RedisError:
        raise HTTPException(503, "Quota service unavailable") from None
    if retry >= 0:
        raise HTTPException(429, "Rate limit exceeded", headers={"Retry-After": str(max(1, retry))})
