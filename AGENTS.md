# DashHub development rules

## Design for every installation

DashHub is a shared project for people with different devices, services, networks and preferences. Apply these rules to every new widget, integration and change to existing features.

- Keep personal setup details in local configuration. Never hardcode the maintainer's IP addresses, hostnames, credentials, entity IDs, device names, resource IDs, mount paths, location, time zone, units, or dashboard layout in shared code.
- Use existing integrations and their configuration. Store connection settings in Extensions. Store resource selections and display preferences in widget settings.
- Discover resources from connected services. Provide searchable selectors, multiple selections where applicable, and custom mappings for devices with different names or capabilities.
- Let users select the data source in the dashboard editor when a widget supports multiple providers. Keep setup controls in the editor. Use provider-specific features only when the selected provider supports them.
- Support different numbers of devices, nodes, containers, storage pools and sensors. Derive names, labels, units and capabilities from actual data or user settings.
- Require only the integrations necessary for the selected source. Keep optional features usable when other integrations are absent.
- Use sensible defaults that work across installations. Ask the user to select a resource when automatic selection is ambiguous. Use clearly labeled examples in documentation.
- Show clear messages for missing setup, unavailable data, unsupported features and stale data. Include the steps or settings needed to resolve each condition.
- Preserve existing saved configurations and profiles. Let recipients of shared profiles connect their own services and select their own resources.
- Document the supported sources, required setup, selection controls and provider limitations.
- Verify new behavior with a fresh installation, a configuration different from the maintainer's, and missing or disconnected sources. Test multiple resources, existing configurations and different regional settings where applicable.

See [CONTRIBUTING.md](CONTRIBUTING.md) for the project's other development conventions and checks.
