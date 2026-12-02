from django.db.models.signals import post_delete, post_save
from django.dispatch import receiver

from .models import Edge, Node
from .services import routing


@receiver(post_save, sender=Node)
@receiver(post_delete, sender=Node)
@receiver(post_save, sender=Edge)
@receiver(post_delete, sender=Edge)
def _on_graph_change(sender, **kwargs):
    routing.invalidate_graph()
