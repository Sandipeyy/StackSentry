# Security policy

StackSentry 0.9.x is intended for trusted, self-hosted operators. It is not a hardened multi-tenant service.

Please report suspected vulnerabilities privately through GitHub's **Report a vulnerability** feature if it is enabled for this repository. Include affected versions, impact and reproducible steps. Do not include live credentials, private monitoring URLs or personal data in reports.

Do not expose the operator dashboard or API directly to untrusted networks. Use HTTPS through a trusted reverse proxy, keep the API key private, and restrict the host's outbound network access. The API uses one shared operator key; it does not provide per-user identities, scoped credentials or multi-tenant isolation.

The HTTP target validation layer rejects private and special-use destinations and validates redirects, but DNS resolution is not pinned to the eventual connection. DNS rebinding and deployment-level egress controls require additional hardening before accepting monitor targets from untrusted users.

Security fixes are developed against the latest supported release. Please update to the latest patch release after a fix is published.
