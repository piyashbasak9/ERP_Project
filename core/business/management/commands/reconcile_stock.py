from django.core.management.base import BaseCommand, CommandError

from core.branch.models import Branch
from core.business.services import reconcile_stock_levels


class Command(BaseCommand):
    help = "Compare Business stock levels with the append-only movement ledger."

    def add_arguments(self, parser):
        parser.add_argument("--branch", type=int)

    def handle(self, *args, **options):
        branch_id = options["branch"]
        branch_ids = None
        if branch_id is not None:
            branch = Branch.unscoped.filter(pk=branch_id).first()
            if branch is None:
                raise CommandError("The selected branch does not exist.")
            branch_ids = {branch.pk}

        differences = reconcile_stock_levels(branch_ids=branch_ids)
        if not differences:
            self.stdout.write(self.style.SUCCESS("PASS: no stock differences found."))
            return

        for difference in differences:
            self.stdout.write(
                "DIFF: branch={branch} product={product} "
                "level_quantity={level_quantity} movement_quantity={movement_quantity} "
                "level_average_cost={level_average_cost} "
                "movement_average_cost={movement_average_cost} "
                "level_value={level_value} movement_value={movement_value}".format(
                    **difference
                )
            )
        raise CommandError(
            f"Found {len(differences)} stock reconciliation difference(s)."
        )
