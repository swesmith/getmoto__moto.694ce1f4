from typing import TYPE_CHECKING, Any, Dict, Optional

from moto.core.common_models import BaseModel
from moto.core.utils import unix_time, utcnow
from moto.moto_api._internal import mock_random

from ..exceptions import SWFWorkflowExecutionClosedError
from .timeout import Timeout

if TYPE_CHECKING:
    from .activity_type import ActivityType
    from .workflow_execution import WorkflowExecution


class ActivityTask(BaseModel):
    def __init__(
        self,
        activity_id: str,
        activity_type: "ActivityType",
        scheduled_event_id: int,
        workflow_execution: "WorkflowExecution",
        timeouts: Dict[str, Any],
        workflow_input: Any = None,
    ):
        self.activity_id = activity_id
        self.activity_type = activity_type
        self.details = None
        self.input = workflow_input
        self.last_heartbeat_timestamp = unix_time()
        self.scheduled_event_id = scheduled_event_id
        self.started_event_id: Optional[int] = None
        self.state = "SCHEDULED"
        self.task_token = str(mock_random.uuid4())
        self.timeouts = timeouts
        self.timeout_type: Optional[str] = None
        self.workflow_execution = workflow_execution
        # this is *not* necessarily coherent with workflow execution history,
        # but that shouldn't be a problem for tests
        self.scheduled_at = utcnow()

    def _check_workflow_execution_open(self) -> None:
        if not self.workflow_execution.open:
            raise SWFWorkflowExecutionClosedError()

    @property
    def open(self) -> bool:
        return self.state in ["SCHEDULED", "STARTED"]

    def to_full_dict(self) -> Dict[str, Any]:
        hsh: Dict[str, Any] = {
            "activityId": self.activity_id,
            "activityType": self.activity_type.to_short_dict(),
            "taskToken": self.task_token,
            "startedEventId": self.started_event_id,
            "workflowExecution": self.workflow_execution.to_short_dict(),
        }
        if self.input:
            hsh["input"] = self.input
        return hsh

    def start(self, started_event_id: int) -> None:
        self.state = "STARTED"
        self.started_event_id = started_event_id

    def complete(self) -> None:
        self._check_workflow_execution_open()
        self.state = "COMPLETED"

    def fail(self) -> None:
        self._check_workflow_execution_open()
        self.state = "FAILED"

    def reset_heartbeat_clock(self) -> None:
        self.last_heartbeat_timestamp = unix_time()

    def first_timeout(self) -> Optional[Timeout]:
        """
        Check if any timeout has occurred for this activity task and return the first one.
    
        Returns:
            Optional[Timeout]: The first timeout that occurred, or None if no timeout occurred.
        """
        now = utcnow()
    
        # Check schedule-to-start timeout (only applies when in SCHEDULED state)
        if self.state == "SCHEDULED" and "scheduleToStart" in self.timeouts:
            schedule_to_start = self.timeouts["scheduleToStart"]
            schedule_duration = (now - self.scheduled_at).total_seconds()
            if schedule_duration > schedule_to_start:
                return Timeout("SCHEDULE_TO_START", schedule_to_start, schedule_duration)
    
        # Check schedule-to-close timeout (applies in any state)
        if "scheduleToClose" in self.timeouts:
            schedule_duration = (now - self.scheduled_at).total_seconds()
            schedule_to_close = self.timeouts["scheduleToClose"]
            if schedule_duration > schedule_to_close:
                return Timeout("SCHEDULE_TO_CLOSE", schedule_to_close, schedule_duration)
    
        # Check start-to-close and heartbeat timeouts (only apply when in STARTED state)
        if self.state == "STARTED":
            # Check start-to-close timeout
            if "startToClose" in self.timeouts:
                start_to_close = self.timeouts["startToClose"]
                start_duration = (now - self.scheduled_at).total_seconds()
                if self.started_event_id is not None and start_duration > start_to_close:
                    return Timeout("START_TO_CLOSE", start_to_close, start_duration)
        
            # Check heartbeat timeout
            if "heartbeat" in self.timeouts:
                heartbeat = self.timeouts["heartbeat"]
                time_since_heartbeat = unix_time() - self.last_heartbeat_timestamp
                if time_since_heartbeat > heartbeat:
                    return Timeout("HEARTBEAT", heartbeat, time_since_heartbeat)
    
        return None
    def process_timeouts(self) -> None:
        _timeout = self.first_timeout()
        if _timeout:
            self.timeout(_timeout)

    def timeout(self, _timeout: Timeout) -> None:
        self._check_workflow_execution_open()
        self.state = "TIMED_OUT"
        self.timeout_type = _timeout.kind
