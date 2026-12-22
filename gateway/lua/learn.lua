-- Add one vote and let old votes fade, so a model that changes is noticed.
-- KEYS: score hash   ARGV: good(1/0), memory (e.g. 0.99)
local h = redis.call('HMGET', KEYS[1], 'good', 'bad')
local keep = tonumber(ARGV[2])
local good, bad = (tonumber(h[1]) or 0) * keep, (tonumber(h[2]) or 0) * keep
if ARGV[1] == '1' then good = good + 1 else bad = bad + 1 end
redis.call('HSET', KEYS[1], 'good', tostring(good), 'bad', tostring(bad))
redis.call('EXPIRE', KEYS[1], 2592000)
return 1
