# First Contact commissioning

This procedure has not been run. The files in `examples/first_contact/` are blank manifests. They are not measurements.

The tipping bucket and the water are the mechanism. The dry contact is one instrument. An independent orientation record is a second instrument. The KCP controller is neither the bucket nor either instrument. Those four roles stay named `tipping-bucket`, `dry-contact`, `independent-orientation`, and `kcp-controller`.

Use a raised container and a manual clip so water reaches the bucket by gravity. Do not use a mains-powered pump. Do not connect the bucket, the contact, or the controller to mains power. Keep every board outside the splash path. One person stays with the pour. Stop if water approaches a board, a cable, or the controller. Do not leave the clip open unattended.

No board is flashed from this procedure. Pin maps stay unassigned until the exact boards are identified.

## Blank records

Each experiment has one JSONL manifest. `result` stays `not_run`. `physical_execution_proved` stays false. Event lines, when a session is actually attended, use `quality` `imported` or `missing`. This release rejects any other result.

```
py -3.12 -m klein.first_contact.verify examples/first_contact
```

The command checks the five blanks, checks that the mechanism and the instruments are different roles, and rehearses the planning model. A rehearsal status is not a pour.

## Attended sessions

Write event lines only while the named person is present. Do not invent a pulse count or an orientation afterward.

1. Disconnect the controller. Release a gravity-fed pour. The dry-contact instrument may log pulses. The controller process is not running. Every line in `fc-1.jsonl` keeps `controller_connected` false. A pour note uses role `mechanism` and kind `pour`. A contact note uses role `pulse_instrument` and kind `pulse`.

2. Record pulses and, separately, the side of the bucket. The orientation line uses role `orientation_instrument`. The verifier does not score whether those records agree.

3. Leave the pulse instrument running and miss the orientation observation on purpose. The missed line uses kind `missed`, quality `missing`, and orientation `unknown`. The model does not keep a side across that gap.

4. After that gap, record one independent look with kind `independent_orientation`. That line can make the rehearsal model correctable again. It is an imported note, not a measurement, and it does not by itself restore a physical claim.

5. Start the controller, stop it while the pour can still move the bucket, then start it again. Add a `controller_gap` line for the interval. Reconcile the software session with the instrument log. The software resume does not fill in tips that no instrument recorded.

After the session, run the verify command again. It will still report `result` `not_run` and `physical_execution_proved` false. Scoring the pour is not part of the sealed 1.0.0a3 release.

On `development/first-contact`, a separate physical experiment record can hold an attended session. It is described in `docs/FIRST_CONTACT_PHYSICAL.md`. The blanks above stay blanks. A consistent record is not verified physical execution.
