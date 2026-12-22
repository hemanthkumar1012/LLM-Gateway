-- Two token buckets (requests/min and tokens/min) checked as one step.
-- Either both are charged or neither is.
-- KEYS: request bucket, token bucket   ARGV: rpm, tpm, tokens wanted
-- Returns {allowed, retry_after_ms, requests_left}
local t = redis.call('TIME')
local now = t[1] * 1000 + math.floor(t[2] / 1000)

local function level(key, cap)
  local h = redis.call('HMGET', key, 'level', 'ts')
  if not h[1] then return cap end
  local elapsed = math.max(0, now - tonumber(h[2]))
  return math.min(cap, tonumber(h[1]) + elapsed * cap / 60000)
end

local caps  = {tonumber(ARGV[1]), tonumber(ARGV[2])}
local wants = {1, tonumber(ARGV[3])}
local levels, wait = {}, 0
for i = 1, 2 do
  levels[i] = level(KEYS[i], caps[i])
  if levels[i] < wants[i] then
    wait = math.max(wait, math.ceil((wants[i] - levels[i]) * 60000 / caps[i]))
  end
end
if wait > 0 then return {0, wait, math.floor(levels[1])} end
for i = 1, 2 do
  redis.call('HSET', KEYS[i], 'level', tostring(levels[i] - wants[i]), 'ts', now)
  redis.call('PEXPIRE', KEYS[i], 120000)
end
return {1, 0, math.floor(levels[1] - 1)}
