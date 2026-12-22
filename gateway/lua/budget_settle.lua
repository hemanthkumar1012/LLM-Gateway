-- Swap a hold for the real cost.
-- KEYS: spent, holds, expiry   ARGV: id, actual cost, key_ttl_s
local amt = redis.call('HGET', KEYS[2], ARGV[1])
if amt then
  redis.call('HINCRBY', KEYS[2], '_total', 0 - tonumber(amt))  -- not -x: minus zero is "-0", which Redis refuses
  redis.call('HDEL', KEYS[2], ARGV[1])
  redis.call('ZREM', KEYS[3], ARGV[1])
end
local spent = redis.call('INCRBY', KEYS[1], ARGV[2])
redis.call('EXPIRE', KEYS[1], ARGV[3])
return spent
