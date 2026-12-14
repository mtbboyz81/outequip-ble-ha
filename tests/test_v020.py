"""Standalone simulations: no Bluetooth or real Home Assistant required."""
import asyncio
from dataclasses import replace
import importlib.util
from pathlib import Path
import sys
import time
import types
import unittest
from unittest.mock import AsyncMock, patch

ROOT = Path(__file__).resolve().parents[1] / 'custom_components' / 'outequip_ble'
PACKAGE = 'outequip_v020_test'
# Isolate the test package from the real Home Assistant integration.
pkg = types.ModuleType(PACKAGE); pkg.__path__ = [str(ROOT)]
sys.modules[PACKAGE] = pkg

def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module

p = load(PACKAGE+'.protocol', ROOT/'protocol.py')

def frame(key, value, width=1):
    prefix = bytes((90,90,5+width,1,key)) + value.to_bytes(width,'big')
    return prefix + bytes((sum(prefix)&255,13,10))

class FakeClient:
    def __init__(self):
        self.services = types.SimpleNamespace(get_service=lambda _: self)
        self.sent=[]; self.values={1:2,2:1,3:72,4:3,7:22,8:18,18:128,
                                   5:115,6:30,10:0,16:2,19:0,28:1,66:1}
        self.skip=set(); self.change=True; self.corrupt=False
    def get_characteristic(self, uuid):
        return types.SimpleNamespace(properties=['notify'] if uuid==p.RX_UUID else ['write'])
    async def start_notify(self, char, cb): self.cb=cb
    async def write_gatt_char(self, char, data, response):
        key,value=data[4:6]; self.sent.append((key,value))
        if key in self.skip: return
        if value and self.change: self.values[key]=value
        if self.corrupt: self.cb(None,b'bad')
        self.cb(None,frame(key,self.values[key],2 if key in (18,19) else 1))

class ProtocolTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.c=FakeClient(); self.s=p.Session(self.c)
        self.sleep=patch.object(p.asyncio,'sleep',new=AsyncMock()); self.sleep.start(); self.addCleanup(self.sleep.stop)
        await self.s.start()
    def test_registry_and_encoding(self):
        self.assertEqual(len(p.REGISTERS),14)
        self.assertEqual(p.encode(1,0).hex(),'5a5a06010100bc0d0a')
        self.assertEqual(p.decode(frame(19,520,2)),(19,520))
        self.assertEqual(p.decode(frame(10,0)),(10,0))
        self.assertIsNone(p.decode(frame(5,115,2)))
        self.assertIsNone(p.decode(frame(99,1)))
        corrupt=bytearray(frame(1,1)); corrupt[-3]^=1
        self.assertIsNone(p.decode(corrupt))
        for k in p.CANDIDATES:
            self.assertEqual(p.encode(k)[5],0)
            with self.assertRaises(ValueError): p.encode(k,1)
    async def test_snapshot_baseline_and_field_times(self):
        self.c.corrupt=True
        snap=await self.s.snapshot()
        self.assertEqual((snap.power,snap.setpoint,snap.voltage),(2,72,12.8))
        self.assertEqual(set(snap.field_times),{p.REGISTERS[k].name for k in p.FIELDS})
        self.assertEqual(self.c.sent,[(k,0) for k in p.FIELDS])
        self.assertEqual(self.s.stats['invalid_frames'],7)
    async def test_capture_reads_only_zero_is_raw(self):
        result=await self.s.capture_candidates()
        self.assertEqual(self.c.sent,[(k,0) for k in p.CANDIDATES])
        self.assertEqual(result['0x13_current'],{'raw':0,'status':'unverified'})
        self.assertEqual(result['0x0A_lcd']['raw'],0)
    async def test_candidate_timeout_is_not_zero(self):
        self.c.skip={19}
        with patch.object(p,'TIMEOUT',0.005): result=await self.s.capture_candidates()
        self.assertIsNone(result['0x13_current']['raw'])
        self.assertEqual(result['0x1C_light']['raw'],1)
        self.assertEqual(self.s.stats['timeouts'],1)
    async def test_partial_snapshot(self):
        self.c.skip={8}
        with patch.object(p,'TIMEOUT',0.005): snap=await self.s.snapshot()
        self.assertIsNone(snap.outlet); self.assertNotIn('outlet',snap.field_times)
        self.assertEqual(snap.voltage,12.8)
    async def test_no_new_writes(self):
        for k in p.CANDIDATES:
            with self.assertRaises(ValueError): await self.s.write_verified(k,2)
        with self.assertRaises(ValueError): await self.s.write_verified(2,4)
        self.assertEqual(self.c.sent,[])
    async def test_verified_off(self):
        await self.s.write_verified(1,1)
        self.assertEqual(self.c.sent,[(1,0),(1,1),(1,0),(1,0)])
    async def test_no_replay_on_mismatch(self):
        self.c.change=False
        with self.assertRaises(p.ProtocolError): await self.s.write_verified(1,1)
        self.assertEqual(self.c.sent.count((1,1)),1)
    async def test_interlock(self):
        allowed=True
        def gate():
            if not allowed: raise p.ProtocolError('blocked')
        self.s.check_allowed=gate
        original=self.c.write_gatt_char
        async def changed(char,data,response):
            nonlocal allowed
            await original(char,data,response)
            if data[4:6]==bytes((1,1)): allowed=False
        self.c.write_gatt_char=changed
        with self.assertRaises(p.ProtocolError): await self.s.write_verified(1,1)
        self.assertEqual(self.c.sent,[(1,0),(1,1)])

# Minimal interface stubs are deliberately not a real HA runtime test.
def stubs():
    names=['bleak','homeassistant','homeassistant.components','homeassistant.components.bluetooth',
           'homeassistant.const','homeassistant.core','homeassistant.exceptions','homeassistant.helpers',
           'homeassistant.helpers.event','homeassistant.helpers.update_coordinator']
    m={n:types.ModuleType(n) for n in names}
    for n in ('homeassistant','homeassistant.components','homeassistant.helpers'): m[n].__path__=[]
    m['bleak'].BleakClient=object
    bt=m['homeassistant.components.bluetooth']; m['homeassistant.components'].bluetooth=bt
    bt.async_ble_device_from_address=lambda *a,**k: object(); bt.async_address_present=lambda *a,**k: True
    m['homeassistant.const'].Platform=types.SimpleNamespace(CLIMATE='climate',SENSOR='sensor',BUTTON='button')
    m['homeassistant.core'].HomeAssistant=object
    m['homeassistant.exceptions'].HomeAssistantError=type('HomeAssistantError',(Exception,),{})
    m['homeassistant.helpers.event'].async_track_time_interval=lambda *a: lambda: None
    class Coordinator:
        def __init__(self,hass,*a,**k): self.hass=hass; self.data=None
        def async_set_updated_data(self,data): self.data=data
        def async_update_listeners(self): pass
    m['homeassistant.helpers.update_coordinator'].DataUpdateCoordinator=Coordinator
    return m

class CoordinatorTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.modules=patch.dict(sys.modules,stubs()); self.modules.start(); self.addCleanup(self.modules.stop)
        # The overlay ships const.py unchanged for standalone testing.
        load(PACKAGE+'.const',ROOT/'const.py')
        self.i=load(PACKAGE+'.coordinator',ROOT/'__init__.py')
        self.ign=types.SimpleNamespace(state='off')
        hass=types.SimpleNamespace(states=types.SimpleNamespace(get=lambda _:self.ign))
        entry=types.SimpleNamespace(data={'address':'AA:BB:CC:DD:EE:FF','ignition_entity':'binary_sensor.ignition','poll_seconds':60},options={})
        self.c=self.i.OutEquipCoordinator(hass,entry)
    def snapshot(self):
        now=time.monotonic()
        return p.Snapshot(2,1,72,3,22,18,12.8,now,{k:now for k in self.i.FIELD_NAMES})
    def test_age_and_missing_state(self):
        old=self.snapshot(); self.c.data=old
        self.assertEqual(self.c.value('outlet'),18)
        self.c.data=replace(old,field_times={**old.field_times,'outlet':time.monotonic()-301})
        self.assertIsNone(self.c.value('outlet')); self.assertTrue(self.c.fresh)
    def test_partial_merge_does_not_freshen_old_field_or_reuse_mode(self):
        old=self.snapshot(); times={k:v for k,v in old.field_times.items() if k not in ('outlet','mode')}
        partial=replace(old,outlet=None,mode=None,field_times=times)
        merged=self.c.merge_snapshot(partial,old)
        self.assertEqual(merged.outlet,18); self.assertEqual(merged.field_times['outlet'],old.field_times['outlet'])
        self.assertIsNone(merged.mode); self.assertNotIn('mode',merged.field_times)
    async def test_blocked_ignition_never_connects(self):
        self.ign.state='unknown'
        with patch.object(self.i,'BleakClient') as client:
            with self.assertRaises(self.i.HomeAssistantError): await self.c.exchange()
            client.assert_not_called()
    async def test_poll_backoff(self):
        with patch.object(self.c,'exchange',new=AsyncMock(side_effect=self.i.HomeAssistantError('failure'))) as fn:
            await self.c.poll(None); await self.c.poll(None)
            self.assertEqual(fn.await_count,1); self.assertEqual(self.c.poll_failures,1)
            self.assertGreater(self.c.next_poll,time.monotonic())
    async def test_busy_does_not_queue(self):
        async with self.c.lock:
            with self.assertRaises(self.i.HomeAssistantError): await self.c.exchange()
    async def test_connection_retry_then_close(self):
        events=[]
        class Client:
            def __init__(self,*a,**k): self.fail=not events; events.append('new')
            async def __aenter__(self):
                if self.fail: raise OSError('connect failed')
                return self
            async def __aexit__(self,*a): events.append('closed')
            async def disconnect(self): events.append('cleanup')
        with patch.object(self.i,'BleakClient',Client), patch.object(self.i.asyncio,'sleep',new=AsyncMock()):
            from contextlib import AsyncExitStack
            async with AsyncExitStack() as stack: await self.c.connect(stack,False)
        self.assertEqual(events,['new','cleanup','new','closed'])
        self.assertEqual(self.c.stats['connect_attempts'],2)
    async def test_failed_command_invalidates_state_no_replay(self):
        self.c.data=self.snapshot()
        class Client:
            def __init__(self,*a,**k): pass
            async def __aenter__(self): return self
            async def __aexit__(self,*a): pass
        class Session:
            def __init__(self,*a): pass
            async def start(self): pass
        op=AsyncMock(side_effect=OSError('lost after write'))
        with patch.object(self.i,'BleakClient',Client),patch.object(self.i,'Session',Session):
            with self.assertRaises(self.i.HomeAssistantError): await self.c.exchange(op)
        self.assertIsNone(self.c.data); self.assertEqual(op.await_count,1)
    async def test_failed_refresh_preserves_timestamp(self):
        old=self.snapshot(); self.c.data=old
        with patch.object(self.c,'connect',new=AsyncMock(side_effect=OSError('lost'))):
            with self.assertRaises(self.i.HomeAssistantError): await self.c.exchange()
        self.assertIs(self.c.data,old); self.assertIsNotNone(self.c.last_error)

if __name__=='__main__': unittest.main()
