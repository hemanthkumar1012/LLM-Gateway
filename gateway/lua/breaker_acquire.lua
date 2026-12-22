-- May this request use the target?  0 = no, 1 = yes, 2 = yes, as the one recovery probe
-- KEYS: breaker hash   ARGV: probe_ttl_ms
local t = redis.call('TIME')
local now = t[1] * 1000 + math.floor(t[2] / 1000)
local h = redis.call('HMGET', KEYS[1], 'open_until', 'probe_until')
if not h[1] then return 1 end
if now < tonumber(h[1]) then return 0 end
if h[2] and now < tonumber(h[2]) then return 0 end
redis.call('HSET', KEYS[1], 'probe_until', now + tonumber(ARGV[1]))
return 2
