-- Correct the token bucket once real usage is known.
-- KEYS: token bucket   ARGV: tpm, delta (positive = give back, negative = charge more)
local h = redis.call('HMGET', KEYS[1], 'level', 'ts')
if not h[1] then return 0 end
local new = math.min(tonumber(ARGV[1]), tonumber(h[1]) + tonumber(ARGV[2]))
redis.call('HSET', KEYS[1], 'level', tostring(new))
return 1
