from django.db import models
from . managers import CustomUserManager
from django.contrib.auth.models import AbstractBaseUser, PermissionsMixin
from django.utils import timezone
from django.conf import settings



class CustomUser(AbstractBaseUser, PermissionsMixin):
    username = None
    email = models.EmailField(unique=True)
    first_name = models.CharField(max_length=100)
    last_name = models.CharField(max_length=120)
    is_active = models.BooleanField(default=True)
    news_emails = models.BooleanField(default=False, verbose_name='Email me occasional PandaSpeak news and platform updates', help_text='Optional. Change this anytime in Email Preferences. Essential service emails are separate.')
    is_staff = models.BooleanField(default=False)
    date_joined = models.DateTimeField(default=timezone.now)

    is_teacher = models.BooleanField(default=False, verbose_name="Are you a teacher?")
    # Teacher self-introduction (Cece, Jan 2, 2027): teachers write
    # 300-1000 characters in Traditional Chinese at registration.
    # It goes to the manager (support inbox) for review; a teacher's
    # account is activated only after the manager approves it, and
    # only then can the teacher connect Stripe for payouts.
    teacher_intro = models.TextField(blank=True, default='')
    # When the emailed verification link was clicked. For students
    # this coincides with activation; for teachers it only starts
    # the manager review, so the two moments need separate records.
    email_verified_at = models.DateTimeField(null=True, blank=True)
    # Birthday (Cece, 2026-12-31): students give it on the register
    # form; the age derived from it is one of the indicators the Study
    # Buddy finder matches on.
    date_of_birth = models.DateField(null=True, blank=True, verbose_name='Birthday')

    @property
    def current_age(self):
        """Age in whole years from date_of_birth, or None if unknown."""
        if not self.date_of_birth:
            return None
        today = timezone.localdate()
        dob = self.date_of_birth
        return (today.year - dob.year
                - ((today.month, today.day) < (dob.month, dob.day)))
    LEARNING_LEVEL_CHOICES = [
        ('level1', 'Level I'),
        ('level2', 'Level II'),
        ('level3', 'Level III'),
    ]
    learning_level = models.CharField(
        max_length=10,
        choices=LEARNING_LEVEL_CHOICES,
        default='level1',
    )
    
    stripe_account_id = models.CharField(max_length=255, blank=True, null=True)
    stripe_payouts_enabled = models.BooleanField(default=False)
    stripe_connect_terms_accepted_at = models.DateTimeField(blank=True, null=True)
    stripe_connect_terms_version = models.CharField(max_length=40, blank=True, default="")

    def get_full_name(self):
        return f"{self.first_name} {self.last_name}".strip()

    USERNAME_FIELD = 'email'
    REQUIRED_FIELDS = []

    objects = CustomUserManager()

    def __str__(self):
        return self.email
    

class Announcement(models.Model):
    subject = models.CharField(max_length=200)
    body = models.TextField()
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    created_at = models.DateTimeField(auto_now_add=True)
    queued_at = models.DateTimeField(null=True, blank=True)


class AnnouncementDelivery(models.Model):
    announcement = models.ForeignKey(Announcement, on_delete=models.CASCADE, related_name='deliveries')
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    status = models.CharField(max_length=12, default='pending')

    class Meta:
        constraints = [models.UniqueConstraint(fields=['announcement', 'user'], name='unique_announcement_user')]


class TermsOfService(models.Model):
    content = models.TextField()
    last_updated = models.DateTimeField(auto_now=True)

    def __str__(self):
        return f"Terms of Service (Last Updated: {self.last_updated.strftime('%Y-%m-%d')})"


class PrivacyPolicy(models.Model):
    content = models.TextField()
    last_updated = models.DateTimeField(auto_now=True)

    def __str__(self):
        return f"Privacy Policy (Last Updated: {self.last_updated.strftime('%Y-%m-%d')})"




class PlacementQuestion(models.Model):
    LEVEL_CHOICES = [
        ('level1', 'Level I - Beginner'),
        ('level2', 'Level II - Intermediate'),
        ('level3', 'Level III - Advanced'),
    ]
    ANSWER_CHOICES = [
        ('A', 'A'),
        ('B', 'B'),
        ('C', 'C'),
        ('D', 'D'),
    ]
    level = models.CharField(
        max_length=20,
        choices=LEVEL_CHOICES
    )
    prompt = models.TextField()
    choice_a = models.CharField(max_length=500)
    choice_b = models.CharField(max_length=500)
    choice_c = models.CharField(max_length=500)
    choice_d = models.CharField(max_length=500)

    correct_answer = models.CharField(max_length=1, choices=ANSWER_CHOICES)
    audio = models.FileField(
        upload_to = 'placement_audio/', 
        blank=True,
        null=True
    )
    order = models.PositiveIntegerField(default=1)

    def __str__(self):
        return f"{self.get_level_display()} - Question {self.order}"


class PlacementTestAttempt(models.Model):
    LEVEL_CHOICES = [
        ('level1', 'Level I - Beginner'),
        ('level2', 'Level II - Intermediate'),
        ('level3', 'Level III - Advanced'),
    ]

    session_key_hash = models.CharField(max_length=64, db_index=True)
    ip_address_hash = models.CharField(max_length=64, db_index=True)
    total_correct = models.PositiveIntegerField()
    total_questions = models.PositiveIntegerField()
    overall_percentage = models.PositiveSmallIntegerField()
    recommended_level = models.CharField(max_length=10, choices=LEVEL_CHOICES)
    result_email = models.EmailField(blank=True)
    emailed_at = models.DateTimeField(blank=True, null=True)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ['-created_at']

    def __str__(self):
        return f"Placement attempt {self.pk} - {self.get_recommended_level_display()}"




class Notification(models.Model):
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='notifications'
    )
    title = models.CharField(max_length=255)
    message = models.TextField()
    link = models.CharField(
        max_length=500,
        blank=True,
        null=True
    )
    is_read = models.BooleanField(default=False)
    is_completed = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at']

    def __str__(self):
        return f"{self.user} - {self.title}"




class PushSubscription(models.Model):
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='push_subscriptions'
    )
    endpoint = models.TextField(unique=True)
    p256dh = models.TextField()
    auth = models.TextField()

    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"{self.user.email} - Push Subscription"


class LeadMagnetSignup(models.Model):
    """Email captured via a free lead magnet (e.g. the BoPoMoFo chart)."""
    email = models.EmailField(unique=True)
    source = models.CharField(max_length=64, default='bopomofo-chart')
    traffic_source = models.CharField(max_length=64, default='', blank=True)
    referrer = models.CharField(max_length=500, default='', blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    unsubscribed = models.BooleanField(default=False)
    followup_day2_sent = models.BooleanField(default=False)
    followup_day5_sent = models.BooleanField(default=False)

    def __str__(self):
        return f"{self.email} ({self.source})"


class ChallengeServe(models.Model):
    """One 60-Second Challenge question served to a visitor.

    Stores a hash of the visitor's IP (never the raw address) so the
    challenge endpoint can avoid repeating a word/idiom for the same
    visitor until the whole bank has cycled.
    """
    ip_hash = models.CharField(max_length=64, db_index=True)
    item_text = models.CharField(max_length=100)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at']


class DailyVisitor(models.Model):
    """One unique website visitor on one day (added 2026-11-19).

    The visitor key is a SHA-256 hash of IP + user agent — the raw IP is
    never stored. One row per visitor per day powers the visitor counts
    on the manager dashboard.
    """
    visitor_key = models.CharField(max_length=64, db_index=True)
    date = models.DateField(db_index=True)

    class Meta:
        unique_together = ('visitor_key', 'date')
        ordering = ['-date']


class VisitorAction(models.Model):
    """One visitor performing one tracked action on one day.

    Powers the engagement numbers on the manager dashboard's Website
    Visitors card: talking to the Panda assistant ('help_chat'), playing
    the 60-Second Challenge ('challenge_play'), viewing the register
    page ('register_view'), the tutoring page ('tutoring_view', the
    course list), a course detail page ('course_detail_view'), and the
    About Us page ('about_view'), and completing the free placement
    test ('placement_test'). Visitor keys match DailyVisitor's hashing.
    """
    visitor_key = models.CharField(max_length=64, db_index=True)
    action = models.CharField(max_length=30, db_index=True)
    date = models.DateField(db_index=True)

    class Meta:
        unique_together = ('visitor_key', 'action', 'date')
        ordering = ['-date']


class PendingRegistration(models.Model):
    """A registration that has passed the form but not the email code.

    Cece (2026-12-26): no account is created until the visitor proves
    they control the email address by entering the 6-digit code we
    send. The form data lives here (password already hashed) and the
    CustomUser is only created once the code checks out; the account
    then still starts inactive and must be activated through the
    emailed verification link, exactly as before.
    """

    email = models.EmailField(unique=True)
    first_name = models.CharField(max_length=100)
    last_name = models.CharField(max_length=120)
    password_hash = models.CharField(max_length=255)
    is_teacher = models.BooleanField(default=False)
    teacher_intro = models.TextField(blank=True, default='')
    date_of_birth = models.DateField(null=True, blank=True)
    news_emails = models.BooleanField(default=False)
    referral_code = models.CharField(max_length=32, blank=True, default='')
    code_hash = models.CharField(max_length=255)
    code_sent_at = models.DateTimeField(default=timezone.now)
    attempts = models.PositiveSmallIntegerField(default=0)
    resends = models.PositiveSmallIntegerField(default=0)
    created_at = models.DateTimeField(default=timezone.now)

    class Meta:
        ordering = ['-created_at']

    def __str__(self):
        return f'Pending registration for {self.email}'
