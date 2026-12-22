-- May this request start? The rate limit and the budget are checked in one step and one trip.
-- Either everything is charged or nothing is.
-- KEYS: request bucket, token bucket, spent, holds (hash id->amount, plus _total), expiry (zset)
-- ARGV: rpm, tpm, tokens wanted, budget, amount, id, hold_ms, key_ttl_s   (money is integer micro-dollars)
-- Returns {1, requests left}, {0, retry_after_ms, requests left} or {2, spent, held}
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

-- A hold expires when a gateway crashed or stalled in the middle of a request. The provider may already
-- have written the answer and will charge for it, so the hold is charged in full, not given back.
-- spec/Budget.tla shows how giving it back can cross the budget.
local spent_key, holds, expiry = KEYS[3], KEYS[4], KEYS[5]
for _, id in ipairs(redis.call('ZRANGEBYSCORE', expiry, '-inf', now)) do
  local amt = redis.call('HGET', holds, id)
  if amt then
    redis.call('HINCRBY', holds, '_total', 0 - tonumber(amt))  -- not -x: minus zero is "-0", which Redis refuses
    redis.call('HDEL', holds, id)
    redis.call('INCRBY', spent_key, amt)
    redis.call('EXPIRE', spent_key, ARGV[8])
  end
  redis.call('ZREM', expiry, id)
end
local spent = tonumber(redis.call('GET', spent_key) or '0')
local held  = tonumber(redis.call('HGET', holds, '_total') or '0')
local amount = tonumber(ARGV[5])
if spent + held + amount > tonumber(ARGV[4]) then return {2, spent, held} end

for i = 1, 2 do
  redis.call('HSET', KEYS[i], 'level', tostring(levels[i] - wants[i]), 'ts', now)
  redis.call('PEXPIRE', KEYS[i], 120000)
end
redis.call('HSET', holds, ARGV[6], amount)
redis.call('HINCRBY', holds, '_total', amount)
redis.call('ZADD', expiry, now + tonumber(ARGV[7]), ARGV[6])
redis.call('EXPIRE', holds, ARGV[8])
redis.call('EXPIRE', expiry, ARGV[8])
return {1, math.floor(levels[1] - 1)}
