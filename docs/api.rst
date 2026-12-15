API Reference
=============

This reference is generated from the SDK's type-annotated Python API. Each
service delegates to the shared HTTP pipeline, preserving session handling,
retries, and typed errors.

Clients
-------

.. autoclass:: hark.HarkClient
   :members:
   :inherited-members:
   :show-inheritance:

.. autoclass:: hark.AsyncHarkClient
   :members:
   :inherited-members:
   :show-inheritance:

Services
--------

.. autoclass:: hark.SyncAuthService
   :members:

.. autoclass:: hark.AsyncAuthService
   :members:

.. autoclass:: hark.SyncChatService
   :members:

.. autoclass:: hark.AsyncChatService
   :members:

.. autoclass:: hark.SyncSettingsService
   :members:

.. autoclass:: hark.AsyncSettingsService
   :members:

Models
------

.. autoclass:: hark.User
   :members:

.. autoclass:: hark.SessionInfo
   :members:

.. autoclass:: hark.AccountSwitcher
   :members:

.. autoclass:: hark.HarkAccount
   :members:

.. autoclass:: hark.Conversation
   :members:

.. autoclass:: hark.ConversationStatus
   :members:

.. autoclass:: hark.Message
   :members:

.. autoclass:: hark.ToolCall
   :members:

.. autoclass:: hark.HistoryPage
   :members:

.. autoclass:: hark.Cursor
   :members:

.. autoclass:: hark.PagePointer
   :members:

.. autoclass:: hark.SearchResults
   :members:

.. autoclass:: hark.ConnectionInventory
   :members:

.. autoclass:: hark.Connector
   :members:

.. autoclass:: hark.BillingSummary
   :members:

Realtime
--------

.. autoclass:: hark.realtime.RealtimeEvent
   :members:

.. autoclass:: hark.realtime.RealtimeMonitor
   :members:

.. autofunction:: hark.realtime.poll_events

Exceptions
----------

.. automodule:: hark.exceptions
   :members:
   :show-inheritance:
