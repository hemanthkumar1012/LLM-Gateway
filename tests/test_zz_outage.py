"""Runs last, because it stops Redis."""


async def test_redis_down_refuses_instead_of_spending_blindly(api, stack):
    stack["redis_proc"].terminate()
    stack["redis_proc"].wait()
    r = await api.ask()
    assert r.status_code == 503 and r.json()["error"]["code"] == "limits_unavailable"
    console = await api.c.post(stack["gw"][0] + "/api/guest", headers={"x-console": "1"})
    assert console.status_code == 503 and "error" in console.json()
