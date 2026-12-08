from django.conf import settings
from django.db import models

class Profile(models.Model):
    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    otp_secret = models.CharField(max_length=64, blank=True)
    last_step = models.BigIntegerField(default=-1)

class Service(models.Model):
    stylist = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    cents = models.PositiveIntegerField()
    created = models.DateTimeField(auto_now_add=True, db_index=True)
    request_id = models.UUIDField(unique=True)

class Correction(models.Model):
    service = models.ForeignKey(Service, related_name="corrections", on_delete=models.PROTECT)
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    before = models.PositiveIntegerField()
    after = models.PositiveIntegerField()
    created = models.DateTimeField(auto_now_add=True)

class AccessLink(models.Model):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    digest = models.CharField(max_length=64, unique=True)
    purpose = models.CharField(max_length=10)
    expires = models.DateTimeField()
    used = models.BooleanField(default=False)

class Attempt(models.Model):
    key = models.CharField(max_length=64, unique=True)
    window = models.DateTimeField()
    count = models.PositiveIntegerField(default=0)
