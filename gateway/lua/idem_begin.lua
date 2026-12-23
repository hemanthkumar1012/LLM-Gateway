-- Is this the first request with this key?
-- KEYS: record   ARGV: digest of the payload, token of this request, lease_ms, ttl_s
-- Returns {'new'}, {'conflict'}, {'running'}, {'unknown'} or {'done', answer}
local t = redis.call('TIME')
local now = t[1] * 1000 + math.floor(t[2] / 1000)
local h = redis.call('HMGET', KEYS[1], 'digest', 'state', 'lease', 'answer')
if not h[1] then
  redis.call('HSET', KEYS[1], 'digest', ARGV[1], 'state', 'running', 'token', ARGV[2], 'lease', now + tonumber(ARGV[3]))
  redis.call('EXPIRE', KEYS[1], ARGV[4])
  return {'new'}
end
if h[1] ~= ARGV[1] then return {'conflict'} end
if h[2] == 'done' then return {'done', h[4]} end
-- The gateway that worked on it is gone or stuck. The provider may have answered and billed, so it is not asked again.
if h[2] == 'running' and now < tonumber(h[3]) then return {'running'} end
return {'unknown'}
