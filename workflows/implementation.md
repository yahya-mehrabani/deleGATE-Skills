# Workflow: implementation
Planning -> (Architecture, optional) -> Implementation -> Testing -> Independent review -> Integration -> Final verification.
- Add the architecture step when the change crosses modules or introduces new interfaces.
- Testing and review tasks depend on implementation and use different agents from the implementer when more than one is available.
- Integrate only accepted work; run the full suite on the integrated result (final verification) since individually-passing branches can break each other.
