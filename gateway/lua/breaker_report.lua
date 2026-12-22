-- Record the result of a call.
-- KEYS: breaker hash
-- ARGV: ok(1/0), probe(1/0), window_calls, min_failures, failure_rate, open_ms, force_open_ms
-- Returns 1 if this call opened the breaker.
local t = redis.call('TIME')
local now = t[1] * 1000 + math.floor(t[2] / 1000)
local ok, probe = ARGV[1] == '1', ARGV[2] == '1'
local open_ms, force = tonumber(ARGV[6]), tonumber(ARGV[7])

local function open(ms)
  redis.call('DEL', KEYS[1])
  redis.call('HSET', KEYS[1], 'open_until', now + ms)
  redis.call('PEXPIRE', KEYS[1], ms + 600000)
  return 1
end

if probe then
  if ok then redis.call('DEL', KEYS[1]) return 0 end
  -- The wait stays constant. One probe per period costs almost nothing, and in load tests
  -- a doubling wait only delayed recovery.
  return open(math.max(force, open_ms))
end
local h = redis.call('HMGET', KEYS[1], 'open_until', 'last')
-- Already open: late results from older requests must not change the state.
if h[1] then return 0 end
if force > 0 then return open(force) end

-- Judge the last N calls, not the last N seconds. In a busy time window, hundreds of old
-- successes would hide a provider that has just died.
local last = string.sub((h[2] or '') .. (ok and '1' or '0'), -tonumber(ARGV[3]))
local _, fail = string.gsub(last, '0', '')
if fail >= tonumber(ARGV[4]) and fail / #last >= tonumber(ARGV[5]) then return open(open_ms) end
redis.call('HSET', KEYS[1], 'last', last)
redis.call('PEXPIRE', KEYS[1], 60000)
return 0
