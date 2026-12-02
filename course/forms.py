from datetime import datetime, time
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError, available_timezones

from django import forms
from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.exceptions import ObjectDoesNotExist, ValidationError
from django.forms import inlineformset_factory
from django.utils import timezone as django_timezone

from .models import Course, StudentGroup, TimeSlot, WEEKDAY_CHOICES

User = get_user_model()

COMMON_TIMEZONE_CHOICES = [
    ("America/Chicago", "Houston /Chicago"), ("America/New_York", "New York"),
    ("America/Los_Angeles", "Los Angeles"), ("America/Denver", "Denver"),
    ("America/Phoenix", "Phoenix"), ("Pacific/Honolulu", "Hawaii"),
    ("Asia/Tokyo", "Tokyo"), ("Asia/Shanghai", "Shanghai"),
    ("Asia/Singapore", "Singapore"), ("Asia/Taipei", "Taipei"),
    ("Asia/Seoul", "Seoul"), ("Asia/Beijing", "Beijing"),
    ("Europe/London", "London"), ("Europe/Paris", "Paris"),
    ("Australia/Sydney", "Sydney"),
]
HOUR_CHOICES = [(f"{h:02d}:00", f"{h:02d}:00") for h in range(24)]

def _zoneinfo_or_default(name):
    try:
        return ZoneInfo(name)
    except (ZoneInfoNotFoundError, TypeError, ValueError):
        return ZoneInfo(settings.TIME_ZONE)

def _clock_time(dt):
    """'7:00 PM' — 12-hour clock without a leading zero on the hour."""
    return dt.strftime('%I:%M %p').lstrip('0')

class CourseForm(forms.ModelForm):
    available_days = forms.MultipleChoiceField(choices=WEEKDAY_CHOICES,widget=forms.CheckboxSelectMultiple,required=True,label='Teaching days')
    initial_capacity = forms.IntegerField(min_value=1,initial=1,required=False,widget=forms.HiddenInput())
    daily_start_time = forms.ChoiceField(choices=HOUR_CHOICES,required=True,label="Daily start time",widget=forms.Select())
    daily_end_time = forms.ChoiceField(choices=HOUR_CHOICES,required=True,label="Daily end time",widget=forms.Select())
    teacher_timezone = forms.ChoiceField(choices=COMMON_TIMEZONE_CHOICES,initial="America/Chicago",required=True,label="Your time zone",help_text="Choose the time zone you use for this teaching schedule. Students will see the session time converted to their local time.")
    class Meta:
        model=Course
        fields=['title','description','session_type','max_students','price','duration_minutes','image','video_url','start_date','end_date','available_days','daily_start_time','daily_end_time','teacher_timezone']
        labels={'session_type':'Tutoring session type','max_students':'Maximum students per session','price':'Price per student'}
        help_texts={'session_type':'Private Tutoring allows one student per session. Group Tutoring allows multiple students to book the same session.','max_students':'For Group Tutoring, set how many students may book each session. Private Tutoring is always limited to one student.','price':'For Group Tutoring, this is the amount charged to each student who books a seat.','duration_minutes':'The weekly schedule table is designed in hourly time slots. If the lesson is less than one hour, such as 30 minutes, the timetable will still show one-hour availability.'}
        widgets={'start_date':forms.DateInput(attrs={'type':'date'}),'end_date':forms.DateInput(attrs={'type':'date'}),'session_type':forms.Select(attrs={'class':'form-select'}),'max_students':forms.NumberInput(attrs={'min':1})}
    def __init__(self,*args,**kwargs):
        super().__init__(*args,**kwargs)
        if self.instance and self.instance.pk:
            if self.instance.available_days:self.initial['available_days']=self.instance.available_days.split(',')
            self.initial['initial_capacity']=self.instance.max_students
    def clean(self):
        cleaned=super().clean(); start_date=cleaned.get('start_date'); end_date=cleaned.get('end_date'); start_time=cleaned.get('daily_start_time'); end_time=cleaned.get('daily_end_time'); session_type=cleaned.get('session_type') or getattr(self,'forced_session_type',None) or 'private'; max_students=cleaned.get('max_students') or getattr(self,'forced_max_students',None) or 1
        if start_date and end_date and end_date<start_date:raise ValidationError("End date must be on or after start date.")
        if start_time: cleaned['daily_start_time']=time(int(start_time.split(':')[0]),int(start_time.split(':')[1]))
        if end_time: cleaned['daily_end_time']=time(int(end_time.split(':')[0]),int(end_time.split(':')[1]))
        if cleaned.get('daily_start_time') and cleaned.get('daily_end_time') and cleaned['daily_end_time']<=cleaned['daily_start_time']:raise ValidationError("Daily end time must be after daily start time.")
        if session_type=='private':cleaned['max_students']=1; cleaned['initial_capacity']=1
        else:
            if max_students<2:self.add_error('max_students','Group tutoring must allow at least 2 students.')
            cleaned['initial_capacity']=max_students
        return cleaned
    def save(self,commit=True):
        obj=super().save(commit=False); obj.available_days=','.join(self.cleaned_data.get('available_days',[])); obj.max_students=self.cleaned_data.get('max_students') or 1
        if commit:obj.save()
        return obj

class PrivateCourseForm(CourseForm):
    forced_session_type='private'; forced_max_students=1
    class Meta(CourseForm.Meta):
        exclude=['session_type','max_students']
        labels={**CourseForm.Meta.labels,'price':'Session price'}
        help_texts={**CourseForm.Meta.help_texts,'price':'This is the amount charged to the student for each private tutoring session.'}
    def clean(self):
        cleaned=super().clean(); cleaned['session_type']='private'; cleaned['max_students']=1; cleaned['initial_capacity']=1; return cleaned
    def save(self,commit=True):
        obj=super().save(commit=False); obj.session_type='private'; obj.max_students=1
        if commit:obj.save()
        return obj

class GroupCourseForm(CourseForm):
    forced_session_type='group'
    class Meta(CourseForm.Meta):
        exclude=['session_type']
        labels={**CourseForm.Meta.labels,'max_students':'Maximum group size','price':'Price per student'}
    def clean(self):
        cleaned=super().clean(); cleaned['session_type']='group'; max_students=cleaned.get('max_students') or 1
        if max_students<2:self.add_error('max_students','A group class must allow at least 2 students.')
        cleaned['initial_capacity']=max_students; return cleaned
    def save(self,commit=True):
        obj=super().save(commit=False); obj.session_type='group'; obj.max_students=self.cleaned_data.get('max_students') or 2
        if commit:obj.save()
        return obj

class RequestedGroupCourseForm(GroupCourseForm):
    """Streamlined teacher form for a student-requested group class."""
    class Meta(GroupCourseForm.Meta):
        exclude=['session_type','description','image','video_url']
        labels={**CourseForm.Meta.labels,'max_students':'Maximum group size','price':'Price per student'}
    def save(self,commit=True):
        obj=super().save(commit=False); obj.description=''
        if commit:obj.save()
        return obj

class GenerateMoreTimeSlotsForm(forms.Form):
    start_date=forms.DateField(widget=forms.DateInput(attrs={'type':'date'})); end_date=forms.DateField(widget=forms.DateInput(attrs={'type':'date'})); available_days=forms.MultipleChoiceField(choices=WEEKDAY_CHOICES,widget=forms.CheckboxSelectMultiple,required=True,label='Teaching days'); daily_start_time=forms.ChoiceField(choices=HOUR_CHOICES,required=True,label="Daily start time",widget=forms.Select()); daily_end_time=forms.ChoiceField(choices=HOUR_CHOICES,required=True,label="Daily end time",widget=forms.Select()); capacity=forms.IntegerField(min_value=1,initial=1,required=False,label='Capacity per time slot')
    def clean(self):
        cleaned=super().clean(); sd=cleaned.get('start_date'); ed=cleaned.get('end_date'); st=cleaned.get('daily_start_time'); et=cleaned.get('daily_end_time')
        if sd and ed and ed<sd:raise ValidationError("End date must be on or after start date.")
        if st:cleaned['daily_start_time']=time(int(st.split(':')[0]),int(st.split(':')[1]))
        if et:cleaned['daily_end_time']=time(int(et.split(':')[0]),int(et.split(':')[1]))
        if cleaned.get('daily_start_time') and cleaned.get('daily_end_time') and cleaned['daily_end_time']<=cleaned['daily_start_time']:raise ValidationError("Daily end time must be after daily start time.")
        return cleaned

class TimeSlotForm(forms.ModelForm):
    # Whether clean() confines slots to the course's stored start/end
    # dates. That confinement suits editing slots within a course's
    # original run; the Add Time Slots flow on an existing course turns
    # it off (see AddTimeSlotsForm) because its whole purpose is adding
    # sessions beyond the course's original dates.
    enforce_course_date_range=True
    start_time=forms.DateTimeField(widget=forms.DateTimeInput(attrs={'type':'datetime-local'}),input_formats=['%Y-%m-%dT%H:%M']); end_time=forms.DateTimeField(widget=forms.DateTimeInput(attrs={'type':'datetime-local'}),input_formats=['%Y-%m-%dT%H:%M'])
    class Meta:
        model=TimeSlot; fields=['capacity','start_time','end_time']; labels={'start_time':'Session start (date & time)','end_time':'Session end (date & time)'}
    def __init__(self,*args,**kwargs):
        self.course=kwargs.pop("course",None); super().__init__(*args,**kwargs)
        if self.course:
            self.fields['capacity'].initial=self.course.max_students
            if self.course.session_type=='private':self.fields['capacity'].widget=forms.HiddenInput(); self.fields['capacity'].initial=1
            else:self.fields['capacity'].help_text=f'This group course allows up to {self.course.max_students} students per session.'
    def clean(self):
        cleaned=super().clean(); start=cleaned.get('start_time'); end=cleaned.get('end_time')
        if not start or not end:return cleaned
        if end<=start:raise ValidationError("End time must be after start time.")
        course=self.course
        if course is None:
            try:course=self.instance.course
            except ObjectDoesNotExist:course=None
        if course:
            if self.enforce_course_date_range:
                if course.start_date and start.date()<course.start_date:raise ValidationError(f"Time slot start time must be on or after {course.start_date}.")
                if course.end_date and start.date()>course.end_date:raise ValidationError(f"Time slot start time must be on or before {course.end_date}.")
            if course.session_type=='private':cleaned['capacity']=1
            else:
                capacity=cleaned.get('capacity') or course.max_students
                if capacity<2:self.add_error('capacity','A group session must allow at least 2 students.')
                if capacity>course.max_students:self.add_error('capacity',f'Capacity cannot exceed the course maximum of {course.max_students} students.')
            overlapping=TimeSlot.objects.filter(course=course,start_time__lt=end,end_time__gt=start)
            if self.instance and self.instance.pk:overlapping=overlapping.exclude(pk=self.instance.pk)
            conflict=overlapping.order_by('start_time').first()
            if conflict:
                # Name the conflicting slot, rendered in the zone the
                # teacher is working in (the Add Time Slots form's Time
                # zone field when present, else the course's own zone),
                # so they can see exactly what the new slot collides with.
                tz_name=cleaned.get('slot_timezone') or course.teacher_timezone
                tz=_zoneinfo_or_default(tz_name)
                local_start=conflict.start_time.astimezone(tz)
                local_end=conflict.end_time.astimezone(tz)
                zone_label=(tz_name or '').replace('_',' ').split('/')[-1]
                when=(f"{local_start.strftime('%a, %b')} {local_start.day}, "
                      f"{local_start.year}, {_clock_time(local_start)} – "
                      f"{_clock_time(local_end)} {zone_label}")
                raise ValidationError(f"This time slot overlaps an existing time slot for this course ({when}). Please choose a different time.")
        return cleaned

class SessionTimeSlotForm(TimeSlotForm):
    """Base for the forms that describe ONE session with three separate
    inputs — one Session date plus start and end clock times on that
    date — so a teacher can never accidentally pick different dates for
    the start and the end. clean() combines them, in the form's Time
    zone, into the start_time/end_time datetimes everything downstream
    (saving, overlap checks) already works with.

    The Time zone field (starting on the viewer's detected zone when
    the request carries one, else the course's teacher_timezone)
    governs only how the entered date/times are interpreted — it never
    changes the course's stored teacher_timezone.

    Slots here are deliberately NOT confined to the course's stored
    start/end dates: managing sessions on an existing course must work
    beyond the course's original end date."""
    enforce_course_date_range=False
    session_date=forms.DateField(widget=forms.DateInput(attrs={'type':'date'}),label='Session date',help_text='The day of the session. The start and end times below are on this date.')
    start_time=forms.TimeField(widget=forms.TimeInput(attrs={'type':'time'}),label='Start time')
    end_time=forms.TimeField(widget=forms.TimeInput(attrs={'type':'time'}),label='End time',help_text='Same day as the session date above.')
    slot_timezone=forms.ChoiceField(choices=COMMON_TIMEZONE_CHOICES,required=False,label='Time zone',help_text='The start and end times are in this time zone. Students will see the session time converted to their local time.')
    def __init__(self,*args,**kwargs):
        # The viewer's browser-detected zone (passed by the views when
        # the request carries one) becomes the Time zone field's starting
        # value — a teacher working away from home reads the form in the
        # zone they are in. Without it, the field starts on the course's
        # teacher_timezone, as before. Either way it stays changeable.
        viewer_timezone=kwargs.pop('viewer_timezone',None)
        super().__init__(*args,**kwargs)
        tz_name=None
        if viewer_timezone:
            try:
                ZoneInfo(viewer_timezone); tz_name=viewer_timezone
            except (ZoneInfoNotFoundError,TypeError,ValueError):
                tz_name=None
        if tz_name is None and self.course and self.course.teacher_timezone:
            tz_name=self.course.teacher_timezone
        if tz_name:
            choices=list(self.fields['slot_timezone'].choices)
            if tz_name not in {value for value,_label in choices}:
                choices.append((tz_name,tz_name)); self.fields['slot_timezone'].choices=choices
            self.fields['slot_timezone'].initial=tz_name
    def clean(self):
        # Combine the session date and the start/end clock times, in the
        # chosen zone, into the start_time/end_time datetimes BEFORE the
        # parent validation (end-after-start, overlap) compares them
        # against the stored, aware slots — and before ModelForm's
        # _post_clean copies them onto the TimeSlot instance. Start and
        # end always share the one session date, so a session
        # automatically ends the same day it starts.
        tz_name=self.cleaned_data.get('slot_timezone')
        if not tz_name and self.course is not None:
            tz_name=self.course.teacher_timezone
        session_date=self.cleaned_data.get('session_date')
        if tz_name and session_date:
            self.cleaned_data['slot_timezone']=tz_name
            tz=_zoneinfo_or_default(tz_name)
            for field_name in ('start_time','end_time'):
                value=self.cleaned_data.get(field_name)
                if value is not None:
                    combined=datetime.combine(session_date,value)
                    self.cleaned_data[field_name]=django_timezone.make_aware(combined,tz)
        return super().clean()

class AddTimeSlotsForm(SessionTimeSlotForm):
    """One form for adding time slots to an existing course: the session
    described by the shared Session date / Start time / End time / Time
    zone fields, plus two optional extras that build on the session:

    - "Also add this session on these days of the same week": the same
      session is also created on each checked weekday of the week (Monday
      to Sunday) containing the session date — only on days on or after the
      session date, and never duplicating the session's own day.
    - "Repeat weekly until": with this date set, the weekly pattern (the
      session's own day plus any checked extra days) repeats every week
      through that date, via the usual slot-generation path.

    Both empty = just the single slot."""
    extra_days=forms.MultipleChoiceField(choices=WEEKDAY_CHOICES,widget=forms.CheckboxSelectMultiple,required=False,label='Also add this session on these days of the same week (optional)',help_text='The same session is also added on each checked day later in the same week. Days before the session date above are not added, and the session\'s own day is never added twice.')
    repeat_until=forms.DateField(required=False,widget=forms.DateInput(attrs={'type':'date'}),label='Repeat weekly until (optional)',help_text='If set, the session — plus any extra days checked above — repeats every week through this date. This date is the last day of the pattern.')
    def clean(self):
        cleaned=super().clean(); start=cleaned.get('start_time'); until=cleaned.get('repeat_until')
        # Extra days on their own are fine (same-week additions). A
        # repeat-until date turns the session into a weekly series.
        if until and start:
            if until<start.date():self.add_error('repeat_until','The "Repeat weekly until" date must be on or after the session date.')
        return cleaned

class EditTimeSlotForm(SessionTimeSlotForm):
    """Edit ONE existing time slot: its Session date, Start time, End
    time, Time zone interpretation, and Capacity. The parent overlap
    check already excludes the slot being edited, so saving a slot with
    its times unchanged never flags it against itself. One extra guard
    on top of the shared validation: the capacity cannot be set below
    the number of students already booked (confirmed) on the slot —
    their bookings stay attached to the slot whatever time it moves to."""
    def clean(self):
        cleaned=super().clean()
        if self.instance and self.instance.pk:
            booked=self.instance.bookings.filter(status='confirmed').count()
            capacity=cleaned.get('capacity')
            if capacity is not None and capacity<booked:
                self.add_error('capacity',f'Capacity cannot be less than the {booked} student(s) already booked on this time slot.')
        return cleaned
TimeSlotFormSet=inlineformset_factory(Course,TimeSlot,form=TimeSlotForm,extra=5,can_delete=True)

class StudentChoiceField(forms.ModelMultipleChoiceField):
    def label_from_instance(self,student):
        full_name=student.get_full_name().strip(); return f"{full_name} — {student.email}" if full_name else student.email
class StudentGroupForm(forms.ModelForm):
    students=StudentChoiceField(queryset=User.objects.none(),required=False,widget=forms.CheckboxSelectMultiple(attrs={"class":"form-check-input"}))
    class Meta:
        model=StudentGroup; fields=["name","students"]; widgets={"name":forms.TextInput(attrs={"class":"form-control","placeholder":"Enter group name"})}
    def __init__(self,*args,**kwargs):
        super().__init__(*args,**kwargs); self.fields["students"].queryset=User.objects.filter(is_teacher=False,is_active=True,is_staff=False,is_superuser=False).order_by("first_name","last_name","email")
