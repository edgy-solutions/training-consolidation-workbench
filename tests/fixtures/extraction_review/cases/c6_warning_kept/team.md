# Restart the relay

## Restart

> [!CAUTION]
> Restarting drops every message in flight.

1. Stop the relay with `relayctl stop`.
2. Wait 5 seconds.
3. Start the relay with `relayctl start`.

This empties the retry buffer.
