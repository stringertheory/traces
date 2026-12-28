from traces import UNKNOWN, TimeSeries


def test_missing():
    """Example code for dealing with missing measurements: the value isn't
    known while a router is down.
    """
    router_a = TimeSeries(
        [
            (-10, 0),
            (-7, 1),
            (-5, UNKNOWN),
            (0, 3),
            (1, 3),
            (5, UNKNOWN),
        ]
    )
    assert router_a[-6] == 1
    assert router_a[-15] is UNKNOWN
    assert router_a[15] is UNKNOWN

    # a separate signal tells us that router b went down at -1 and 10, and
    # before its first reading
    router_b = TimeSeries([(-8, 0), (-5, 0), (-2, 1), (5, 3)])
    for timestamp in [-1, 10]:
        router_b[timestamp] = UNKNOWN

    assert router_b[-15] is UNKNOWN
    assert router_b[-6] == 0
    assert router_b[0] is UNKNOWN
    assert router_b[7] == 3

    routers = [router_a, router_b]

    # the number of clients is only known while both routers are up
    clients = TimeSeries.merge(routers, operation=sum)
    assert clients[-15] is UNKNOWN
    assert clients[-6] == 1
    assert clients[-0.5] is UNKNOWN
    assert clients[3] is UNKNOWN
    assert clients[15] is UNKNOWN

    system_uptime = clients.is_known()
    assert system_uptime[-15] is False
    assert system_uptime[-6] is True
    assert system_uptime[-1] is False

    # or count the clients of the routers that are up
    clients = TimeSeries.merge(routers, operation=sum, unknown="exclude")
    assert clients[-15] is UNKNOWN
    assert clients[-6] == 1
    assert clients[-0.5] is UNKNOWN
    assert clients[3] == 3
    assert clients[15] is UNKNOWN

    some_uptime = clients.is_known()
    assert some_uptime[-15] is False
    assert some_uptime[-5] is True
    assert some_uptime[-1] is False
