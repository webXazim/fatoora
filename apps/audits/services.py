from .models import AuditEvent

class AuditService:
    @staticmethod
    def log(*, actor=None, action: str, target_type: str, target_id: str, payload=None, request=None):
        return AuditEvent.objects.create(
            actor=actor,
            action=action,
            target_type=target_type,
            target_id=str(target_id),
            payload=payload or {},
            request_id=getattr(request, 'request_id', ''),
            ip_address=(request.META.get('REMOTE_ADDR') if request else None),
            user_agent=(request.META.get('HTTP_USER_AGENT', '') if request else ''),
        )
