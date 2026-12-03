# Security policy

StackSentry 0.9.x is intended for trusted, self-hosted operators. It is not a hardened multi-tenant service.

Please report suspected vulnerabilities privately through GitHub's **Report a vulnerability** feature if it is enabled for this repository. Include affected versions, impact and reproducible steps. Do not include live credentials, private monitoring URLs or personal data in reports.

Do not expose the operator dashboard or API directly to untrusted networks. Use HTTPS through a trusted reverse proxy, keep the API key private, and restrict the host's outbound network access. The API uses one shared operator key; it does not provide per-user identities, scoped credentials or multi-tenant isolation.

HTTP checks now use a connection-time DNS resolver that rejects private and special-use addresses and connects to the exact validated IP while preserving hostname-based TLS verification. Redirect destinations are validated before they are followed. These protections reduce DNS-rebinding risk, but do not replace deployment-level outbound network restrictions or multi-tenant isolation.

Security fixes are developed against the latest supported release. Please update to the latest patch release after a fix is published.
