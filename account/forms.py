from django.contrib.auth.forms import UserCreationForm
from django.core.validators import validate_email
from django.core.exceptions import ValidationError
from . models import CustomUser, PlacementQuestion
from django import forms
from teacher.models import VocabularyCategory, SentenceCategory, IdiomCategory

class CreateUserForm(UserCreationForm):
    # Birthday (Cece, 2026-12-31): students register with their
    # birthday; the age from it is a Study Buddy pairing indicator.
    # Required for students, optional for teachers (see clean()).
    date_of_birth = forms.DateField(
        required=False,
        label='Birthday',
        widget=forms.DateInput(attrs={'type': 'date'}),
        help_text='Students: please enter your birthday — your age helps '
                  'match you with a Study Buddy near your age. Your age '
                  'is never shown to other students.',
    )

    # Teacher self-introduction (Cece, Jan 2, 2027): shown when the
    # visitor identifies as a teacher; validated in clean().
    teacher_intro = forms.CharField(
        required=False,
        label='Introduce yourself in Traditional Chinese',
        widget=forms.Textarea(attrs={'rows': 8}),
        help_text='Teachers only: write 300 to 1,000 characters in '
                  'Traditional Chinese. Our manager reviews it before '
                  'your account is activated.',
    )

    class Meta:
        model = CustomUser
        fields = ['email', 'first_name', 'last_name', 'password1', 'password2', 'is_teacher', 'teacher_intro', 'date_of_birth', 'news_emails']

    def clean_date_of_birth(self):
        dob = self.cleaned_data.get('date_of_birth')
        if dob is None:
            return dob
        from datetime import date
        today = date.today()
        if dob > today:
            raise forms.ValidationError('Your birthday cannot be in the future.')
        age = (today.year - dob.year
               - ((today.month, today.day) < (dob.month, dob.day)))
        if age > 120:
            raise forms.ValidationError('Please check your birthday — that makes you over 120 years old.')
        return dob

    def clean(self):
        cleaned = super().clean()
        if cleaned.get('is_teacher'):
            from .teacher_intro import validate_teacher_intro
            problem = validate_teacher_intro(cleaned.get('teacher_intro') or '')
            if problem:
                self.add_error('teacher_intro', problem)
        if not cleaned.get('is_teacher') and not cleaned.get('date_of_birth'):
            self.add_error(
                'date_of_birth',
                'Please enter your birthday — students need it so we can '
                'match Study Buddies by age.')
        return cleaned

    def clean_email(self):
        email = (self.cleaned_data.get('email') or '').strip().lower()
        try:
            validate_email(email)
        except ValidationError:
            raise forms.ValidationError('Please enter a valid email address.')
        domain = email.rsplit('@', 1)[-1]
        if '.' not in domain or domain.startswith('.') or domain.endswith('.'):
            raise forms.ValidationError('Please enter a valid email address.')
        if CustomUser.objects.filter(email__iexact=email).exists():
            raise forms.ValidationError('An account with this email already exists.')
        # Bogus-signup screening (Cece, 2026-12-26): throwaway inboxes
        # and domains that cannot receive mail are rejected here, at
        # the form, before anything is created.
        from .email_checks import domain_can_receive_mail, is_disposable_domain
        if is_disposable_domain(domain):
            raise forms.ValidationError(
                'This email service is not accepted. Please use a regular email address.')
        if not domain_can_receive_mail(domain):
            raise forms.ValidationError(
                'This email domain cannot receive mail. Please check the address and try again.')
        return email

class AddVocabCategoryForm(forms.ModelForm):
    class Meta:
        model = VocabularyCategory
        fields = '__all__'

class AddSentenceCategoryForm(forms.ModelForm):
    class Meta:
        model = SentenceCategory
        fields = '__all__'

class AddIdiomCategoryForm(forms.ModelForm):
    class Meta:
        model = IdiomCategory
        fields = '__all__'

class PlacementQuestionForm(forms.ModelForm):
    class Meta:
        model = PlacementQuestion
        fields = '__all__'

class PlacementResultEmailForm(forms.Form):
    email = forms.EmailField(
        label='Email address',
        widget=forms.EmailInput(attrs={
            'class': 'form-control',
            'placeholder': 'you@example.com',
            'autocomplete': 'email',
        }),
    )

class ContactForm(forms.Form):
    name = forms.CharField(max_length=120, widget=forms.TextInput(attrs={'class': 'form-control'}))
    email = forms.EmailField(widget=forms.EmailInput(attrs={'class': 'form-control'}))
    subject = forms.CharField(max_length=160, widget=forms.TextInput(attrs={'class': 'form-control'}))
    message = forms.CharField(widget=forms.Textarea(attrs={'class': 'form-control', 'rows': 6}))
    website = forms.CharField(required=False, widget=forms.HiddenInput, label='')

    def clean_website(self):
        value = self.cleaned_data.get('website', '')
        if value:
            raise forms.ValidationError('Invalid submission.')
        return value
