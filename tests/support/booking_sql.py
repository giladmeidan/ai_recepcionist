"""One statement that writes a booking of a real customer, on a database with or
without T306's `bookings.simulated` and T324's `bookings.contact_id` (the isolation
tests' inserts)."""


def booking_sql(
    business: str,
    conversation: str,
    *,
    row_id: str = "gen_random_uuid()",
    key: str = "'create_booking:' || gen_random_uuid()",
    event: str = "'e' || replace(gen_random_uuid()::text, '-', '')",
    service_name: str = "'Haircut'",
    name: str = "'Dana'",
    phone: str = "'+972501234567'",
    contact: str = "null",
) -> str:
    """A booking of a real (not simulated) customer. Written through
    `jsonb_populate_record`, which ignores a key the table does not have, so one
    statement runs on a database with T306's `bookings.simulated` (not null, no default)
    and on one without it (the shared stack, until the merge window). `contact` is the
    booking's contact (T324), dropped the same way where the column is not there yet."""
    return (
        "insert into public.bookings select (jsonb_populate_record("
        "null::public.bookings, jsonb_build_object("
        f"'id', {row_id}, 'business_id', {business}, "
        f"'conversation_id', {conversation}, "
        f"'booking_key', {key}, 'event_id', {event}, 'calendar_provider', 'demo', "
        f"'service_id', gen_random_uuid(), 'service_name', {service_name}, "
        "'starts_at', '2027-03-02 08:00+00'::text, "
        f"'ends_at', '2027-03-02 08:30+00'::text, 'customer_name', {name}, "
        f"'phone', {phone}, 'created_at', now(), 'simulated', false, "
        f"'contact_id', {contact}))).*"
    )
