-- Swap a hold for the real cost, and correct the token bucket.
-- KEYS: token bucket, spent, holds, expiry
-- ARGV: tpm, tokens to give back (negative = charge more), id, actual cost, key_ttl_s
local h = redis.call('HGET', KEYS[1], 'level')
if h then
  redis.call('HSET', KEYS[1], 'level', tostring(math.min(tonumber(ARGV[1]), tonumber(h) + tonumber(ARGV[2]))))
end
local amt = redis.call('HGET', KEYS[3], ARGV[3])
if amt then
  redis.call('HINCRBY', KEYS[3], '_total', 0 - tonumber(amt))  -- see open.lua
  redis.call('HDEL', KEYS[3], ARGV[3])
  redis.call('ZREM', KEYS[4], ARGV[3])
  redis.call('INCRBY', KEYS[2], ARGV[4])
  redis.call('EXPIRE', KEYS[2], ARGV[5])
end
-- No hold: it had expired and was charged in full by open.lua. Adding the real cost would count it twice.
return amt and 1 or 0
