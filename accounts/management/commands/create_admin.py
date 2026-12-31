from django.core.management.base import BaseCommand, CommandError

from accounts.models import User


class Command(BaseCommand):
    help = 'Create a system admin account. Public registration cannot assign the admin role.'

    def add_arguments(self, parser):
        parser.add_argument('--username', required=True)
        parser.add_argument('--password', required=True)
        parser.add_argument('--display-name', default='')
        parser.add_argument('--contact-info', default='')

    def handle(self, *args, **options):
        username = options['username']
        if User.objects.filter(username=username).exists():
            raise CommandError(f'User "{username}" already exists.')

        user = User.objects.create_user(
            username=username,
            password=options['password'],
            display_name=options['display_name'] or username,
            contact_info=options['contact_info'],
            role=User.Role.ADMIN,
            is_staff=True,
            is_superuser=True,
        )
        self.stdout.write(self.style.SUCCESS(f'Admin user "{user.username}" created.'))
