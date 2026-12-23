# Authentication and abuse controls

## Application-level throttles

- Login: 10 attempts per email identifier per 15-minute UTC epoch window by default.
- Registration: 5 attempts per normalized email identifier per hour by default.
- Guruji OTP verification: 5 attempts per authenticated user/booking per 15-minute window by default.
- Identifiers are SHA-256 hashed before persistence; raw email addresses, user IDs and booking IDs are not stored in the rate-limit table.
- Successful login clears the current login-failure bucket.
- Limits are stored in PostgreSQL and updated atomically, so they apply across API replicas.
- Configure with `AUTH_LOGIN_LIMIT`, `AUTH_LOGIN_WINDOW_SECONDS`, `AUTH_REGISTER_LIMIT`, `AUTH_REGISTER_WINDOW_SECONDS`, `OTP_VERIFY_LIMIT` and `OTP_VERIFY_WINDOW_SECONDS`.

## Operational edge controls still required

Application limits are not a substitute for edge protection. Configure Cloudflare/Azure Front Door/WAF rate limits for registration, login, password recovery, OTP and payment endpoints. The application deliberately does not trust arbitrary `X-Forwarded-For` values for client identity.

## Known limitations

- Login limits are keyed by normalized email, not IP/device reputation. Distributed attackers can vary identifiers.
- Registration throttling by email does not prevent high-volume signups using many aliases.
- Password recovery and email/SMS OTP delivery endpoints are not yet implemented.
- Rate-limit rows are cleaned opportunistically; a scheduled retention job and monitoring for abuse patterns are still required.
