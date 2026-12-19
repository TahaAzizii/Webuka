# Adding a Rubika API method to Webuka

Webuka separates the API method name from the high-level convenience interface. This means a new Bot API method can be called immediately without editing Rust code.

## 1. Call a new method immediately

```python
result = await bot.api_call(
    "newRubikaMethod",
    chat_id="CHAT_ID",
    option="value",
)
```

The native Rust transport handles HTTPS, pooled connections, JSON serialization, bounded in-flight request admission, response parsing and error conversion.

## 2. Add a named convenience method when useful

Add a small Python method in `python/webuka/__init__.py`:

```python
async def new_rubika_method(self, chat_id: str, option: str):
    return await self.api_call(
        "newRubikaMethod",
        chat_id=chat_id,
        option=option,
    )
```

Do not add a one-off HTTP implementation. All methods must use the same Rust transport and policy controls.

## 3. Required checks

- Confirm the exact method name and payload fields from the current Rubika Bot API documentation.
- Add request/response tests using a local mock server.
- Add API error and HTTP error tests.
- Decide whether the method is read-only or has side effects.
- Do not retry side-effecting calls automatically unless the API provides an idempotency mechanism.
- Document limits, pagination, rate limits and permission requirements.
- Add a short example.

## Design rule

A new API method should normally require only a single Python wrapper and tests. Rust changes are reserved for new transport primitives or performance-critical shared behavior, never for every API endpoint.
