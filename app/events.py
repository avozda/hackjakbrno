"""Kafka plumbing shared by the api (producer) and inference (consumer) services."""

import asyncio
import json
import logging
from typing import Any, Awaitable, Callable, TypeVar

from aiokafka import AIOKafkaConsumer, AIOKafkaProducer
from aiokafka.errors import KafkaConnectionError

from app import config

log = logging.getLogger(__name__)

T = TypeVar("T", AIOKafkaProducer, AIOKafkaConsumer)


async def _start_with_retry(client: T, name: str, attempts: int = 30, delay: float = 2.0) -> T:
    # Kafka takes a few seconds to accept connections after `docker compose up`.
    for attempt in range(1, attempts + 1):
        try:
            await client.start()
            log.info("%s connected to Kafka at %s", name, config.KAFKA_BOOTSTRAP_SERVERS)
            return client
        except KafkaConnectionError as exc:
            if attempt == attempts:
                raise
            log.warning("%s: Kafka not reachable (%s), retry %d/%d", name, exc, attempt, attempts)
            await asyncio.sleep(delay)
    raise AssertionError("unreachable")


async def start_producer() -> AIOKafkaProducer:
    producer = AIOKafkaProducer(
        bootstrap_servers=config.KAFKA_BOOTSTRAP_SERVERS,
        value_serializer=lambda v: json.dumps(v).encode(),
        key_serializer=lambda k: k.encode() if k else None,
    )
    return await _start_with_retry(producer, "producer")


async def consume(
    topic: str, group_id: str, handler: Callable[[dict[str, Any]], Awaitable[None]]
) -> None:
    """Run `handler` for every JSON message on `topic` until cancelled."""
    consumer = AIOKafkaConsumer(
        topic,
        bootstrap_servers=config.KAFKA_BOOTSTRAP_SERVERS,
        group_id=group_id,
        auto_offset_reset="earliest",
        value_deserializer=lambda b: json.loads(b),
    )
    await _start_with_retry(consumer, f"consumer[{topic}]")
    try:
        async for message in consumer:
            try:
                await handler(message.value)
            except Exception:  # keep consuming; one bad message must not stop the service
                log.exception("handler failed for %s offset %s", topic, message.offset)
    finally:
        await consumer.stop()
