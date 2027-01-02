{ lib }:
lib.fileset.unions [
  ../../contract/public/calls-api.json
  ../../contract/public/owner.json
  (lib.fileset.difference ../../src/puppetroid (
    lib.fileset.unions [
      ../../src/puppetroid/__main__.py
      ../../src/puppetroid/adapter/chat
      ../../src/puppetroid/adapter/kakaotalk
      ../../src/puppetroid/adapter/mcp.py
      ../../src/puppetroid/adapter/notifications.py
      ../../src/puppetroid/adapter/sms.py
      ../../src/puppetroid/adapter/testing.py
      ../../src/puppetroid/audio_helper
      ../../src/puppetroid/cli.py
      ../../src/puppetroid/gateway.py
      ../../src/puppetroid/hosts.py
      ../../src/puppetroid/mcp.py
      ../../src/puppetroid/script.py
    ]
  ))
  ../../tests/adapter/call_service/bench.py
  ../../tests/adapter/call_service/contract.py
  ../../tests/audio_helper/clock.py
  ../../tests/credentials.py
  ../../tests/fakecompanion.py
  ../../tests/fakelink.py
  ../../tests/fakephone.py
  ../../tests/fakescreen.py
  ../../tests/fakeserver.py
  ../../tests/recorded.py
  ../../tests/test_bond.py
  ../../tests/test_call_audio.py
  ../../tests/test_call_ops.py
]
