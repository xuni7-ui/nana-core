"""Semantic proposals, never identity, relationship, goal or execution authority."""
from typing import Literal, Annotated
from pydantic import Field, StringConstraints, model_serializer, model_validator
from ..contracts import DTO
from ..continuity.person_self import ConversationProposal, ConversationDecision

MAX_COMMUNICATION_STRATEGY_SECONDS=86400

MeaningKind=Literal['VENT','CHAT','HELP','SHARE','DECLINE_DEPTH','DECLINE_DELIVERY','REOPEN','REOPEN_DELIVERY','FOCUS','CORRECTION','UNCLEAR','IMPORTANT','PROJECT_STATUS','GROUP_OBSERVE']

class CommunicationChoice(DTO):
    """A bounded way to communicate, not a task, utterance or action grant."""
    approach:Literal['LISTEN','CHAT','EXPLAIN','PLAY','EXPLORE']
    detail:Literal['BRIEF','BALANCED','DEEP','UNSPECIFIED']='UNSPECIFIED'
    follow_up:Literal['NONE','OPTIONAL']='OPTIONAL'

class CommunicationProposal(CommunicationChoice):
    basis_private_record_ids:tuple[Annotated[str,StringConstraints(min_length=1,max_length=128)],...]=Field(default=(),max_length=8)
    strategy_duration_seconds:int|None=Field(default=None,ge=1,le=MAX_COMMUNICATION_STRATEGY_SECONDS)
    end_previous_strategy:bool=False

    @model_validator(mode='after')
    def one_strategy_update(self):
        if self.end_previous_strategy and self.strategy_duration_seconds is not None:
            raise ValueError('end a previous method or retain a method, not both')
        return self

    @model_serializer(mode='wrap')
    def compatible_strategy_wire(self,handler):
        value=handler(self)
        if self.strategy_duration_seconds is None:value.pop('strategy_duration_seconds',None)
        if not self.end_previous_strategy:value.pop('end_previous_strategy',None)
        return value

class DialogueMeaning(DTO):
    communication_proposal:CommunicationProposal|None=None
    kind:MeaningKind
    confidence:Literal['LOW','RELEVANT','HIGH']='LOW'
    conversation_proposal:ConversationProposal|None=None
    recall_query_terms:tuple[Annotated[str,StringConstraints(min_length=2,max_length=64)],...]=Field(default=(),max_length=8)
    recall_saved_note: bool = False
    @model_serializer(mode='wrap')
    def legacy_wire(self,handler):
        value=handler(self)
        if self.communication_proposal is None:value.pop('communication_proposal',None)
        if not self.recall_query_terms:value.pop('recall_query_terms',None)
        if not self.recall_saved_note:value.pop('recall_saved_note',None)
        return value

class DialogueDraft(DTO):
    text:str|None=Field(default=None,max_length=16384)
    claim_memory_ids:tuple[str,...]=Field(default=(),max_length=16)
    effect_status:Literal['NONE','VERIFIED_EFFECT','UNKNOWN']='NONE'

class DialogueRecipient(DTO):
    platform: str = Field(min_length=1, max_length=96)
    binding_id: str = Field(min_length=1, max_length=96)
    conversation_id: str = Field(min_length=1, max_length=128)


class CommunicationStrategy(DTO):
    """A C-owned method hypothesis in the existing Record, never an outcome."""
    contract:Literal['COMMUNICATION_STRATEGY_V1']='COMMUNICATION_STRATEGY_V1'
    owner_identity_id:str
    entity_id:str
    topic:str
    recipient_context:DialogueRecipient|None=None
    choice:CommunicationChoice|None=None
    basis_private_record_ids:tuple[str,...]=Field(default=(),max_length=8)
    state:Literal['ACTIVE','STOPPED']
    source_cycle_id:str
    created_at_us:int=Field(ge=0)
    expires_at_us:int=Field(ge=0)
    effect_status:Literal['NOT_EVALUATED_NO_EFFECT_INFERRED']='NOT_EVALUATED_NO_EFFECT_INFERRED'
    execution_authority:Literal[False]=False

    @model_validator(mode='after')
    def valid_method(self):
        if self.state=='ACTIVE' and (self.choice is None or self.expires_at_us<=self.created_at_us):
            raise ValueError('active method needs a choice and a bounded review window')
        if self.state=='STOPPED' and self.choice is not None:raise ValueError('stopped method has no active choice')
        return self


GroupAlias = Annotated[str, StringConstraints(pattern=r'^[a-f0-9]{32}$')]


class GroupMessage(DTO):
    """Host-observed message coordinates for the current in-memory dialogue."""
    message_ref: GroupAlias
    author_ref: GroupAlias
    mentioned_refs: tuple[GroupAlias, ...] = Field(default=(), max_length=8)
    mentions_self: bool = False
    mentions_everyone: bool = False
    has_quote: bool = False
    correction_order_unresolved: bool = False
    unresolved_mention_refs: tuple[GroupAlias, ...] = Field(default=(), max_length=8)
    quoted_recent_message_ref: GroupAlias | None = None
    plain_text_only: bool = Field(default=False, exclude=True)
    scope_ref: GroupAlias | None = Field(default=None, exclude=True)
    quote_candidate_ref: GroupAlias | None = Field(default=None, exclude=True)
    is_correction: bool = Field(default=False, exclude=True)

    @model_serializer(mode='wrap')
    def omit_unresolved_quote(self, handler):
        value = handler(self)
        if self.quoted_recent_message_ref is None:
            value.pop('quoted_recent_message_ref', None)
        if not self.unresolved_mention_refs:
            value.pop('unresolved_mention_refs', None)
        if not self.correction_order_unresolved:
            value.pop('correction_order_unresolved', None)
        return value


class DialogueTurn(DTO):
    recipient_context: DialogueRecipient | None = None
    group_message: GroupMessage | None = None
    text_truncated: bool = False
    message_memory_id:str
    topic:str=Field(pattern=r'^[a-z][a-z0-9._-]{0,63}$')
    privacy_class:Literal['PUBLIC','PROJECT','PERSONAL']
    speaker:Literal['USER','ASSISTANT']
    support_memory_ids:tuple[str,...]=Field(default=(),max_length=64)
    # An unanswered user input may keep its complete admitted body. Ordinary
    # answered history/assistant excerpts are still assembled at1024 characters.
    text:str=Field(min_length=1,max_length=2048)

    @model_serializer(mode='wrap')
    def legacy_turn_wire(self, handler):
        value = handler(self)
        if not self.text_truncated:
            value.pop('text_truncated', None)
        if self.recipient_context is None:
            value.pop('recipient_context', None)
        if self.group_message is None:
            value.pop('group_message', None)
        return value


class CommunicationPurpose(DTO):
    """Projection of this original C decision, bounded by its cognition request."""
    cycle_id: str = Field(min_length=1, max_length=128)
    respond_to_memory_ids: tuple[str, ...] = Field(min_length=1, max_length=12)
    purpose: str = Field(min_length=1, max_length=512)
    validity: Literal['CURRENT_COGNITIVE_REQUEST_ONLY'] = 'CURRENT_COGNITIVE_REQUEST_ONLY'
    execution_authority: Literal[False] = False
    choice: CommunicationChoice | None = None

    @model_serializer(mode='wrap')
    def compatible_choice_wire(self,handler):
        value=handler(self)
        if self.choice is None:value.pop('choice',None)
        return value


class DialogueContext(DTO):
    recipient_context: DialogueRecipient | None = None
    group_message: GroupMessage | None = None
    reply_character_limit: int = Field(default=16384, ge=1, le=16384)
    communication_purpose: CommunicationPurpose | None = None
    recent_history_truncated:bool=False
    retain_shared_life:bool=False
    conversation_decision:ConversationDecision|None=None
    recent_turns:tuple[DialogueTurn,...]=Field(default=(),max_length=12)
    unanswered_memory_ids:tuple[str,...]=Field(default=(),max_length=3)
    message_memory_id:str
    topic:str=Field(pattern=r'^[a-z][a-z0-9._-]{0,63}$')
    privacy_class:Literal['PUBLIC','PROJECT','PERSONAL']
    project_status_query:bool=False
    video_discussion_history: Literal['PRIOR_EXCHANGE','PRIOR_TOPIC_EXCHANGE','REPEATED_EXCHANGE','REPEATED_TOPIC_EXCHANGE'] | None = None
    video_topic_sharing: Literal['PAUSE','WELCOME'] | None = None
    video_reference: Literal['MULTIPLE_MATCHES_CLARIFY','CHOSE_SILENCE','SHARE_INTENT_DELIVERY_UNVERIFIED'] | None = None
    phase:Literal['INTERPRET','RENDER']
    text:str|None=Field(default=None,max_length=2048)
    judgment:str|None=Field(default=None,max_length=64)
    intention:str|None=Field(default=None,max_length=64)
    context_mode:str|None=Field(default=None,max_length=64)
    effect_status:Literal['NONE','VERIFIED_EFFECT','UNKNOWN']='NONE'

    @model_serializer(mode='wrap')
    def legacy_communication_wire(self, handler):
        value = handler(self)
        if self.video_discussion_history is None:
            value.pop('video_discussion_history', None)
        if self.video_topic_sharing is None:
            value.pop('video_topic_sharing', None)
        if self.video_reference is None:
            value.pop('video_reference', None)
        if self.communication_purpose is None:
            value.pop('communication_purpose', None)
        if not self.unanswered_memory_ids:
            value.pop('unanswered_memory_ids', None)
        if self.recipient_context is None:
            value.pop('recipient_context', None)
        if self.group_message is None:
            value.pop('group_message', None)
        if self.reply_character_limit == 16384:
            value.pop('reply_character_limit', None)
        return value
