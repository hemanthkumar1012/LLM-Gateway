-- Hold the worst-case cost before calling a provider.
-- KEYS: spent, holds (hash id->amount, plus _total), expiry (zset)
-- ARGV: limit, amount, id, hold_ms, key_ttl_s      (money is integer micro-dollars)
-- Returns {allowed, spent, held}
local t = redis.call('TIME')
local now = t[1] * 1000 + math.floor(t[2] / 1000)

-- Release holds left behind by a gateway that crashed mid-request.
for _, id in ipairs(redis.call('ZRANGEBYSCORE', KEYS[3], '-inf', now)) do
  local amt = redis.call('HGET', KEYS[2], id)
  if amt then
    redis.call('HINCRBY', KEYS[2], '_total', 0 - tonumber(amt))  -- not -x: minus zero is "-0", which Redis refuses
    redis.call('HDEL', KEYS[2], id)
  end
  redis.call('ZREM', KEYS[3], id)
end

local spent = tonumber(redis.call('GET', KEYS[1]) or '0')
local held  = tonumber(redis.call('HGET', KEYS[2], '_total') or '0')
local amount = tonumber(ARGV[2])
if spent + held + amount > tonumber(ARGV[1]) then return {0, spent, held} end
redis.call('HSET', KEYS[2], ARGV[3], amount)
redis.call('HINCRBY', KEYS[2], '_total', amount)
redis.call('ZADD', KEYS[3], now + tonumber(ARGV[4]), ARGV[3])
redis.call('EXPIRE', KEYS[2], ARGV[5])
redis.call('EXPIRE', KEYS[3], ARGV[5])
return {1, spent, held + amount}
