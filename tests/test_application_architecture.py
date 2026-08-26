from app.application.events import Event, EventBus
from app.application.state import JarvisState, StateMachine

def test_event_bus_subscribe_unsubscribe_and_publish():
    bus, seen = EventBus(), []
    callback = seen.append
    bus.subscribe("thinking.started", callback); bus.publish(Event("thinking.started"))
    bus.unsubscribe("thinking.started", callback); bus.publish(Event("thinking.started"))
    assert [event.type for event in seen] == ["thinking.started"]

def test_state_machine_rejects_invalid_transition():
    machine = StateMachine()
    machine.transition(JarvisState.THINKING)
    try: machine.transition(JarvisState.LISTENING)
    except ValueError: pass
    else: raise AssertionError("debe rechazar la transicion")
