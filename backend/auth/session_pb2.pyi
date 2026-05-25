from google.protobuf.internal import containers as _containers
from google.protobuf import descriptor as _descriptor
from google.protobuf import message as _message
from collections.abc import Mapping as _Mapping
from typing import ClassVar as _ClassVar, Optional as _Optional

DESCRIPTOR: _descriptor.FileDescriptor

class ExchangeCodeRequest(_message.Message):
    __slots__ = ("code", "client_id", "client_secret", "redirect_uri")
    CODE_FIELD_NUMBER: _ClassVar[int]
    CLIENT_ID_FIELD_NUMBER: _ClassVar[int]
    CLIENT_SECRET_FIELD_NUMBER: _ClassVar[int]
    REDIRECT_URI_FIELD_NUMBER: _ClassVar[int]
    code: str
    client_id: str
    client_secret: str
    redirect_uri: str
    def __init__(self, code: _Optional[str] = ..., client_id: _Optional[str] = ..., client_secret: _Optional[str] = ..., redirect_uri: _Optional[str] = ...) -> None: ...

class ExchangeCodeResponse(_message.Message):
    __slots__ = ("app_session_token", "user_id", "app_id", "claims")
    class ClaimsEntry(_message.Message):
        __slots__ = ("key", "value")
        KEY_FIELD_NUMBER: _ClassVar[int]
        VALUE_FIELD_NUMBER: _ClassVar[int]
        key: str
        value: str
        def __init__(self, key: _Optional[str] = ..., value: _Optional[str] = ...) -> None: ...
    APP_SESSION_TOKEN_FIELD_NUMBER: _ClassVar[int]
    USER_ID_FIELD_NUMBER: _ClassVar[int]
    APP_ID_FIELD_NUMBER: _ClassVar[int]
    CLAIMS_FIELD_NUMBER: _ClassVar[int]
    app_session_token: str
    user_id: str
    app_id: str
    claims: _containers.ScalarMap[str, str]
    def __init__(self, app_session_token: _Optional[str] = ..., user_id: _Optional[str] = ..., app_id: _Optional[str] = ..., claims: _Optional[_Mapping[str, str]] = ...) -> None: ...

class CheckAndExtendRequest(_message.Message):
    __slots__ = ("app_id", "app_session_token")
    APP_ID_FIELD_NUMBER: _ClassVar[int]
    APP_SESSION_TOKEN_FIELD_NUMBER: _ClassVar[int]
    app_id: str
    app_session_token: str
    def __init__(self, app_id: _Optional[str] = ..., app_session_token: _Optional[str] = ...) -> None: ...

class CheckAndExtendResponse(_message.Message):
    __slots__ = ("valid", "user_id", "claims", "denial_reason")
    class ClaimsEntry(_message.Message):
        __slots__ = ("key", "value")
        KEY_FIELD_NUMBER: _ClassVar[int]
        VALUE_FIELD_NUMBER: _ClassVar[int]
        key: str
        value: str
        def __init__(self, key: _Optional[str] = ..., value: _Optional[str] = ...) -> None: ...
    VALID_FIELD_NUMBER: _ClassVar[int]
    USER_ID_FIELD_NUMBER: _ClassVar[int]
    CLAIMS_FIELD_NUMBER: _ClassVar[int]
    DENIAL_REASON_FIELD_NUMBER: _ClassVar[int]
    valid: bool
    user_id: str
    claims: _containers.ScalarMap[str, str]
    denial_reason: str
    def __init__(self, valid: bool = ..., user_id: _Optional[str] = ..., claims: _Optional[_Mapping[str, str]] = ..., denial_reason: _Optional[str] = ...) -> None: ...

class LogoutRequest(_message.Message):
    __slots__ = ("app_id", "app_session_token")
    APP_ID_FIELD_NUMBER: _ClassVar[int]
    APP_SESSION_TOKEN_FIELD_NUMBER: _ClassVar[int]
    app_id: str
    app_session_token: str
    def __init__(self, app_id: _Optional[str] = ..., app_session_token: _Optional[str] = ...) -> None: ...

class LogoutResponse(_message.Message):
    __slots__ = ("success",)
    SUCCESS_FIELD_NUMBER: _ClassVar[int]
    success: bool
    def __init__(self, success: bool = ...) -> None: ...
