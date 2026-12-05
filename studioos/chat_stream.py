"""Bridge the synchronous chat transaction and the cancellable SSE connection."""
from contextlib import aclosing
import json
from threading import Event

import anyio
from fastapi import HTTPException
from fastapi.responses import StreamingResponse

from .provider_stream import ChatStopped, read_stream


class ClosingStreamResponse(StreamingResponse):
    async def stream_response(self, send):
        # Close immediately if the ASGI server raises on a disconnected socket.
        async with aclosing(self.body_iterator):
            await super().stream_response(send)


class ChatStream:
    def __init__(self, send):
        self.send = send
        self.stopped = Event()
        self.provider_scope = None

    def check(self):
        if self.stopped.is_set():
            raise ChatStopped('Chat reply stopped before it finished')

    def step(self, text):
        """Tell the screen which real step has started (one event shape: {'text': ...})."""
        self.check()
        anyio.from_thread.run(self.send.send, ('step', {'text': text}))

    def stop(self):
        self.stopped.set()
        if self.provider_scope is not None:
            self.provider_scope.cancel()

    async def _provider(self, provider, url, headers, body, preview):
        last = ''

        async def publish(raw):
            nonlocal last
            text = preview(raw)
            if text != last:
                await self.send.send(('answer', {'text': text}))
                last = text

        with anyio.CancelScope() as scope:
            self.provider_scope = scope
            try:
                self.check()
                result = await read_stream(provider, url, headers, body, publish)
            finally:
                self.provider_scope = None
        self.check()
        return result

    def provider(self, provider, url, headers, body, preview):
        self.check()
        return anyio.from_thread.run(self._provider, provider, url, headers, body, preview)


def response_for(turn):
    async def events():
        send, receive = anyio.create_memory_object_stream(4)
        stream = ChatStream(send)

        def complete():
            try:
                payload = turn(stream)
                cards = payload.pop('record_cards', None)
                if cards:
                    stream.check()
                    anyio.from_thread.run(send.send, ('record_cards', cards))
                result = ('result', payload)
            except ChatStopped:
                return
            except HTTPException as error:
                result = ('error', {'status': error.status_code, 'detail': error.detail})
            except Exception:
                result = ('error', {'status': 500, 'detail': 'Could not finish the chat reply.'})
            stream.check()
            anyio.from_thread.run(send.send, result)

        async def run_turn():
            async with send:
                try:
                    await anyio.to_thread.run_sync(complete)
                except (ChatStopped, anyio.BrokenResourceError, anyio.ClosedResourceError):
                    pass

        async with anyio.create_task_group() as tasks:
            tasks.start_soon(run_turn)
            try:
                yield ': thinking\n\n'
                async with receive:
                    while True:
                        with anyio.move_on_after(1) as idle:
                            try:
                                event, data = await receive.receive()
                            except anyio.EndOfStream:
                                break
                        if idle.cancelled_caught:
                            yield ': waiting\n\n'
                            continue
                        yield f'event: {event}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n'
            finally:
                stream.stop()
                tasks.cancel_scope.cancel()

    return ClosingStreamResponse(events(), media_type='text/event-stream',
                                  headers={'Cache-Control': 'no-store', 'X-Accel-Buffering': 'no'})
