"""The circuit breaker between the page's server and the agent.

Author: Animesh Kumar Dubey
"""

from frontend.breaker import Breaker


def send(breaker, well):
    if not breaker.lets_through():
        return False
    breaker.done(well)
    return True


def test_it_opens_when_half_of_the_messages_failed_and_tries_again_after_a_rest():
    clock = [0.0]
    breaker = Breaker(now=lambda: clock[0])
    assert all(send(breaker, well) for well in [True, False] * 5)
    assert not send(breaker, True)

    clock[0] = 10
    assert breaker.lets_through()  # one message tries it
    assert not breaker.lets_through()  # the others wait for how it ends
    breaker.done(False)
    clock[0] = 19
    assert not breaker.lets_through()

    clock[0] = 20
    assert send(breaker, True)
    assert all(send(breaker, well) for well in [False] * 9)  # it counts from the start again


def test_a_few_failures_change_nothing():
    breaker = Breaker()
    assert all(send(breaker, False) for _ in range(9))  # too few to judge by
    breaker = Breaker()
    assert all(send(breaker, well) for well in [True] * 16 + [False] * 9)
