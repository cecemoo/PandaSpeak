from django.shortcuts import render
import stripe
from subscription.checkout_consent import record_tutoring_consent, tutoring_consent_given
from subscription.purchase_blocklist import purchase_blocked_response
from django.conf import settings
from django.contrib.auth.decorators import login_required
from django.contrib.auth.mixins import LoginRequiredMixin
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.urls import reverse
from django.views.generic import ListView, DetailView, CreateView, TemplateView
import json
from django.http import JsonResponse
from django.views.decorators.http import require_POST
from .models import Course, TimeSlot, Booking
from .forms import AddTimeSlotsForm, CourseForm, EditTimeSlotForm, GenerateMoreTimeSlotsForm, TimeSlotFormSet
from .timezone_utils import get_detected_timezone, get_viewer_timezone
from django.contrib import messages
from django.views import View
from datetime import datetime, timedelta, time
import ast
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
from django.core.mail import send_mail
from django.db import transaction
from django.db.models import Count, F, Q
from django.views.generic import TemplateView
import uuid
from django.http import HttpResponse
from django.views.decorators.csrf import csrf_exempt
from decimal import Decimal, ROUND_HALF_UP
from django.contrib.auth import get_user_model



stripe.api_key = settings.STRIPE_SECRET_KEY 


def get_valid_timezone(timezone_name):
    try:
        return ZoneInfo(timezone_name)
    except (ZoneInfoNotFoundError, TypeError, ValueError):
        return ZoneInfo(settings.TIME_ZONE)


def get_student_timezone(request):
    timezone_name = request.session.get("student_timezone")
    if not timezone_name:
        timezone_name = timezone.get_current_timezone_name()
    return timezone_name, get_valid_timezone(timezone_name)


def get_teacher_timezone(course):
    timezone_name = course.teacher_timezone
    if not timezone_name:
        timezone_name = settings.TIME_ZONE
    return timezone_name, get_valid_timezone(timezone_name)


def format_class_time(start_time, end_time, target_timezone):
    local_start = timezone.localtime(
        start_time,
        target_timezone,
    )
    local_end = timezone.localtime(
        end_time,
        target_timezone,
    )

    if local_start.date() == local_end.date():
        return (
            f"{local_start.strftime('%Y-%m-%d %I:%M %p')} – "
            f"{local_end.strftime('%I:%M %p')}"
        )
    return (
        f"{local_start.strftime('%Y-%m-%d %I:%M %p')} – "
        f"{local_end.strftime('%Y-%m-%d %I:%M %p')}"
    )





class CourseListView(ListView):
    model = Course
    template_name = 'course/course_list.html'
    context_object_name = 'courses'
    paginate_by = 12
    ordering = ['-created_at']


class MyCourseListView(LoginRequiredMixin, ListView):
    model = Course
    template_name = 'course/my_course_list.html'
    context_object_name = 'courses'
    paginate_by = 12
    def get_queryset(self):
        return Course.objects.filter(teacher=self.request.user)


class CourseDetailView(DetailView):
    model = Course
    template_name = 'course/course_detail.html'
    context_object_name = 'course'

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        course = self.get_object()
        context['available_slots'] = self.object.time_slots.filter(
            start_time__gte=timezone.now()
        ).order_by('start_time')
        return context


class CourseCreateView(LoginRequiredMixin, View):
    template_name = "course/course_form.html"
    def get(self, request, *args, **kwargs):
        form = CourseForm()
        return render(
            request,
            self.template_name,
            {"form": form},
        )

    def post(self, request, *args, **kwargs):
        form = CourseForm(request.POST, request.FILES)
        if form.is_valid():
            course = form.save(commit=False)
            course.teacher = request.user
            course.save()
            initial_capacity = form.cleaned_data.get(
                "initial_capacity",
                1,
            )
            self.generate_timeslots_for_course(
                course=course,
                capacity=initial_capacity,
            )
            if request.user.is_staff:
                return redirect("lessons")
            return redirect("teacher_dashboard")
        return render(
            request,
            self.template_name,
            {"form": form},
        )

    def generate_timeslots_for_course(
        self,
        course,
        capacity=1,
        start_date=None,
        end_date=None,
        available_days=None,
        daily_start_time=None,
        daily_end_time=None,
        tz_name=None,
    ):
        start_date = start_date or course.start_date
        end_date = end_date or course.end_date
        daily_start_time = (
            daily_start_time or course.daily_start_time
        )
        daily_end_time = (
            daily_end_time or course.daily_end_time
        )
        if not start_date or not end_date:
            return
        if not daily_start_time or not daily_end_time:
            return
        if available_days is None:
            raw = (course.available_days or "").strip()
            parts = []
            try:
                if raw.startswith("["):
                    data = ast.literal_eval(raw)
                    if isinstance(data, (list, tuple)):
                        parts = [str(item) for item in data]
                    else:
                        parts = [str(data)]
                else:
                    parts = [
                        part.strip()
                        for part in raw.split(",")
                        if part.strip()
                    ]
            except (ValueError, SyntaxError):
                cleaned = (
                    raw.replace("[", "")
                    .replace("]", "")
                    .replace('"', "")
                    .replace("'", "")
                )
                parts = [
                    part.strip()
                    for part in cleaned.split(",")
                    if part.strip()
                ]
            allowed_days = [
                int(day)
                for day in parts
                if str(day).isdigit()
            ]
        else:
            allowed_days = [
                int(day)
                for day in available_days
            ]
        if not allowed_days:
            return
        try:
            teacher_tz = ZoneInfo(
                tz_name or course.teacher_timezone
            )
        except (
            ZoneInfoNotFoundError,
            TypeError,
            AttributeError,
        ):
            teacher_tz = ZoneInfo(settings.TIME_ZONE)
        duration = timedelta(
            minutes=course.duration_minutes or 60
        )
        current_day = start_date
        while current_day <= end_date:
            if current_day.weekday() in allowed_days:
                naive_day_start = datetime.combine(
                 current_day,
                 daily_start_time,
                )
                naive_day_end = datetime.combine(
                    current_day,
                    daily_end_time,
                )
                day_start = timezone.make_aware(
                    naive_day_start,
                    teacher_tz,
                )
                day_end = timezone.make_aware(
                    naive_day_end,
                    teacher_tz,
                )
                slot_start = day_start
                while slot_start + duration <= day_end:
                    TimeSlot.objects.update_or_create(
                        course=course,
                        start_time=slot_start,
                        defaults={
                            "end_time": slot_start + duration,
                            "capacity": capacity,
                        },
                    )
                    slot_start += duration
            current_day += timedelta(days=1)



                



class WeeklyScheduleView(LoginRequiredMixin, TemplateView):
    template_name = "course/weekly_schedule.html"
    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        course = get_object_or_404(
            Course,
            pk=kwargs["pk"],
        )

        ctx["course"] = course
        # Render the grid in the viewer's own zone: the browser-detected
        # zone when the request carries one, else this course's zone,
        # else the project zone. Week days and slot placement below are
        # all computed in this zone (passed explicitly to every
        # conversion — no global activation, so nothing leaks into
        # other requests), and a slot lands in the column of the
        # viewer's local date, even across the date line.
        viewer_tz_name, viewer_tz = get_viewer_timezone(
            self.request, course)
        current_tz = viewer_tz
        start_str = self.request.GET.get("start")

        if start_str:
            try:
                week_start = datetime.strptime(
                    start_str,
                    "%Y-%m-%d",
                ).date()
            except ValueError:
                today = timezone.localtime(
                    timezone.now(), current_tz).date()
                week_start = today - timedelta(
                    days=today.weekday()
                )
        else:
            today = timezone.localtime(
                timezone.now(), current_tz).date()
            week_start = today - timedelta(
                days=today.weekday()
            )

        week_end = week_start + timedelta(days=7)
        # Create the beginning and end of the student's local week
        local_week_start = timezone.make_aware(
            datetime.combine(week_start, time.min),
            current_tz,

        )
        local_week_end = timezone.make_aware(
            datetime.combine(week_end, time.min),
            current_tz,
        )
        now = timezone.now()
        timeslots = (
            course.time_slots
            .filter(
                start_time__gte=max(now, local_week_start),
                start_time__lt=local_week_end,
            )
            .select_related("course")
            .prefetch_related("bookings")
            .order_by("start_time")
        )

        slot_map = {}

        for timeslot in timeslots:
            # Convert the stored time to the current student's time zone
            local_start = timezone.localtime(
                timeslot.start_time,
                current_tz,
            )
            local_end = timezone.localtime(
                timeslot.end_time,
                current_tz,
            )
            local_date = local_start.date()
            local_hour = local_start.hour
            if week_start <= local_date < week_end:
                slot_map[(local_date, local_hour)] = {
                    "slot": timeslot,
                    "local_start": local_start,
                    "local_end": local_end,
                }

        days = [
            week_start + timedelta(days=index)
            for index in range(7)
        ]
        hours = []
        for hour in range(24):
            row_cells = []
            for day in days:
                slot_data = slot_map.get((day, hour))
                if slot_data:
                    timeslot = slot_data["slot"]
                    status = (
                        "available"
                        if timeslot.is_available
                        else "full"
                    )
                    row_cells.append({
                        "date": day,
                        "slot": timeslot,
                        "local_start": slot_data["local_start"],
                        "local_end": slot_data["local_end"],
                        "status": status,
                    })
                else:
                    row_cells.append({
                        "date": day,
                        "slot": None,
                        "local_start": None,
                        "local_end": None,
                        "status": "empty",
                    })
            hours.append({
                "hour": hour,
                "cells": row_cells,

            })
        ctx["days"] = days
        ctx["hours"] = hours
        ctx["week_start"] = week_start
        ctx["week_end"] = week_end - timedelta(days=1)
        ctx["prev_start"] = week_start - timedelta(days=7)
        ctx["next_start"] = week_start + timedelta(days=7)
        ctx["student_timezone"] = viewer_tz_name
        ctx["teacher_timezone"] = course.teacher_timezone
        return ctx    




def _safe_manage_next(request):
    """Return the Manage Tutoring Classes URL when the request carries it as
    its ``next`` target, so slot add/generate flows launched from that page
    return there. Any other value is ignored (no open redirects)."""
    manage_url = reverse('teacher_course_bookings')
    candidate = request.POST.get('next') or request.GET.get('next')
    return manage_url if candidate == manage_url else None


class TimeSlotCreateView(LoginRequiredMixin, CreateView):
    """The single "Add Time Slots" form for an existing course. It always
    adds the one session described; checked "extra days" also add that
    session on those weekdays of the same week, and a "Repeat weekly
    until" date turns the whole weekly pattern into a series (same
    generation path as generate_more_timeslots)."""
    model = TimeSlot
    form_class = AddTimeSlotsForm
    template_name = 'course/timeslot_form.html'

    def dispatch(self, request, *args, **kwargs):
        self.course = get_object_or_404(Course, pk=kwargs['pk'], teacher=request.user)
        return super().dispatch(request, *args, **kwargs)

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        kwargs['course'] = self.course
        detected_name, _detected_tz = get_detected_timezone(self.request)
        kwargs['viewer_timezone'] = detected_name
        return kwargs

    def form_valid(self, form):
        course = self.course
        start = form.cleaned_data['start_time']
        end = form.cleaned_data['end_time']
        capacity = form.cleaned_data.get('capacity') or 1
        repeat_until = form.cleaned_data.get('repeat_until')
        extra_days = sorted({
            int(day) for day in (form.cleaned_data.get('extra_days') or [])
        })
        if repeat_until:
            # Weekly series: the pattern is the session's own weekday plus
            # any checked extra days, generated from the session date
            # through the repeat-until date.
            pattern_days = sorted({start.weekday(), *extra_days})
            existing_ids = set(course.time_slots.values_list('pk', flat=True))
            CourseCreateView().generate_timeslots_for_course(
                course,
                capacity=capacity,
                start_date=start.date(),
                end_date=repeat_until,
                available_days=pattern_days,
                daily_start_time=start.time(),
                daily_end_time=end.time(),
                tz_name=form.cleaned_data.get('slot_timezone'),
            )
            created_count = course.time_slots.exclude(pk__in=existing_ids).count()
            if created_count:
                messages.success(self.request, f'{created_count} new time slot(s) added to "{course.title}".')
            else:
                messages.info(self.request, 'No new time slots were added — that schedule already exists for this course.')
            return redirect(self.get_success_url())
        # The session itself (its overlap with existing slots was already
        # rejected by the form), saved first so extra-day candidates are
        # also checked against it.
        self.object = form.save(commit=False)
        self.object.course = course
        self.object.save()
        added = 1
        skipped = 0
        if extra_days:
            session_date = start.date()
            week_monday = session_date - timedelta(days=session_date.weekday())
            duration = end - start
            for weekday in extra_days:
                if weekday == session_date.weekday():
                    continue
                candidate_date = week_monday + timedelta(days=weekday)
                if candidate_date < session_date:
                    continue
                cand_start = start.replace(
                    year=candidate_date.year,
                    month=candidate_date.month,
                    day=candidate_date.day,
                )
                cand_end = cand_start + duration
                if TimeSlot.objects.filter(
                    course=course,
                    start_time__lt=cand_end,
                    end_time__gt=cand_start,
                ).exists():
                    skipped += 1
                    continue
                TimeSlot.objects.create(
                    course=course,
                    start_time=cand_start,
                    end_time=cand_end,
                    capacity=capacity,
                )
                added += 1
        if added == 1 and not skipped:
            messages.success(self.request, f'Time slot added to "{course.title}".')
        elif added > 1:
            messages.success(self.request, f'{added} new time slot(s) added to "{course.title}".')
        if skipped:
            messages.warning(self.request, f'{skipped} day(s) skipped — the session overlaps an existing time slot on that day.')
        return redirect(self.get_success_url())

    def get_success_url(self):
        return _safe_manage_next(self.request) or reverse('course:course_detail', args=[self.course.pk])

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        ctx['course'] = self.course
        ctx['form_action'] = reverse('course:timeslot_add', args=[self.course.pk])
        ctx['page_heading'] = 'Add Time Slots'
        ctx['page_intro'] = 'Fill in one session below to add it as a time slot. You can also check extra days to add the same session on those days in the same week — and, if you like, set a "Repeat weekly until" date to keep that weekly pattern going:'
        ctx['submit_label'] = 'Add Time Slots'
        ctx['merged_form'] = True
        ctx['next_url'] = _safe_manage_next(self.request)
        return ctx



@login_required(login_url='my_login')
def generate_more_timeslots(request, pk):
    course = get_object_or_404(Course, pk=pk, teacher=request.user)
    next_url = _safe_manage_next(request)
    if request.method == 'POST':
        form = GenerateMoreTimeSlotsForm(request.POST)
        if form.is_valid():
            existing_ids = set(course.time_slots.values_list('pk', flat=True))
            CourseCreateView().generate_timeslots_for_course(
                course,
                capacity=form.cleaned_data.get('capacity') or 1,
                start_date=form.cleaned_data['start_date'],
                end_date=form.cleaned_data['end_date'],
                available_days=form.cleaned_data['available_days'],
                daily_start_time=form.cleaned_data['daily_start_time'],
                daily_end_time=form.cleaned_data['daily_end_time'],
            )
            created_count = course.time_slots.exclude(pk__in=existing_ids).count()
            if created_count:
                messages.success(request, f'{created_count} new time slot(s) added to "{course.title}".')
            else:
                messages.info(request, 'No new time slots were added — that schedule already exists for this course.')
            return redirect(next_url or reverse('course:course_detail', args=[course.pk]))
    else:
        form = GenerateMoreTimeSlotsForm(initial={
            'start_date': course.start_date,
            'end_date': course.end_date,
            'available_days': course.available_days,
            'daily_start_time': course.daily_start_time,
            'daily_end_time': course.daily_end_time,
        })
    return render(request, 'course/timeslot_form.html', {
        'form': form,
        'course': course,
        'form_action': reverse('course:generate_more_timeslots', args=[course.pk]),
        'page_heading': 'Add More Time Slots',
        'page_intro': 'Generate time slots for this course across a date range:',
        'submit_label': 'Generate Time Slots',
        'next_url': next_url,
    })


@login_required(login_url='my_login')
@require_POST
def extend_timeslot(request, pk):
    """Extend one of the teacher's own time slots by pushing its end time
    later. Bookings on the slot are untouched — the session simply runs
    longer. Rejected when the slot already ended or the new end would
    overlap another slot of the same course."""
    slot = get_object_or_404(TimeSlot, pk=pk, course__teacher=request.user)
    manage_url = reverse('teacher_course_bookings')
    try:
        extra_minutes = int(request.POST.get('extra_minutes', ''))
    except (TypeError, ValueError):
        extra_minutes = None
    if extra_minutes is None or extra_minutes < 5 or extra_minutes > 240:
        messages.error(request, 'Please choose an extension between 5 and 240 minutes.')
        return redirect(manage_url)
    if slot.end_time <= timezone.now():
        messages.error(request, 'This time slot has already ended and cannot be extended.')
        return redirect(manage_url)
    new_end = slot.end_time + timedelta(minutes=extra_minutes)
    conflict = (
        slot.course.time_slots
        .exclude(pk=slot.pk)
        .filter(start_time__lt=new_end, end_time__gt=slot.start_time)
        .order_by('start_time')
        .first()
    )
    _tz_name, teacher_tz = get_teacher_timezone(slot.course)
    if conflict:
        conflict_start = timezone.localtime(conflict.start_time, teacher_tz).strftime('%b %d, %Y %I:%M %p')
        messages.error(
            request,
            f'Cannot extend this time slot by {extra_minutes} minutes — it would overlap the slot starting {conflict_start}.',
        )
        return redirect(manage_url)
    slot.end_time = new_end
    slot.save(update_fields=['end_time'])
    new_end_local = timezone.localtime(new_end, teacher_tz).strftime('%b %d, %Y %I:%M %p')
    messages.success(
        request,
        f'Time slot for "{slot.course.title}" extended by {extra_minutes} minutes — it now ends at {new_end_local}.',
    )
    return redirect(manage_url)


@login_required(login_url='my_login')
def edit_timeslot(request, pk):
    """Edit one of the teacher's own upcoming time slots: its date,
    start/end times, the time zone those are read in, and its capacity.
    Bookings stay attached to the slot — only the slot's time/capacity
    change, and booked students see the new time. A slot that has
    already ended can no longer be edited."""
    slot = get_object_or_404(TimeSlot, pk=pk, course__teacher=request.user)
    course = slot.course
    manage_url = reverse('teacher_course_bookings')
    if slot.end_time <= timezone.now():
        messages.error(request, 'This time slot has already ended and cannot be edited.')
        return redirect(manage_url)
    next_url = _safe_manage_next(request)
    booked_count = slot.bookings.filter(status='confirmed').count()
    tz_name, teacher_tz = get_teacher_timezone(course)
    # The form's Time zone field starts on the viewer's detected zone
    # when there is one (else the course's zone), and the prefilled
    # date/times are this slot's values expressed in that same zone.
    detected_name, _detected_tz = get_detected_timezone(request)
    form_zone_name = detected_name or tz_name
    form_zone = get_valid_timezone(form_zone_name)
    local_start = timezone.localtime(slot.start_time, form_zone)
    local_end = timezone.localtime(slot.end_time, form_zone)
    current_when = (
        f'{local_start.strftime("%a, %b %d, %Y %I:%M %p")} – '
        f'{local_end.strftime("%I:%M %p")} ({form_zone_name})')
    if request.method == 'POST':
        form = EditTimeSlotForm(
            request.POST, instance=slot, course=course,
            viewer_timezone=detected_name)
        if form.is_valid():
            saved = form.save()
            zone_name = form.cleaned_data.get('slot_timezone') or tz_name
            zone = get_valid_timezone(zone_name)
            new_start = timezone.localtime(saved.start_time, zone)
            new_end = timezone.localtime(saved.end_time, zone)
            zone_label = zone_name.replace('_', ' ').split('/')[-1]
            messages.success(
                request,
                f'Time slot for "{course.title}" updated — '
                f'{new_start.strftime("%a, %b %d, %Y %I:%M %p")} – '
                f'{new_end.strftime("%I:%M %p")} ({zone_label}).',
            )
            return redirect(next_url or manage_url)
    else:
        form = EditTimeSlotForm(
            instance=slot, course=course, viewer_timezone=detected_name,
            initial={
                'session_date': local_start.date(),
                'start_time': local_start.strftime('%H:%M'),
                'end_time': local_end.strftime('%H:%M'),
                'slot_timezone': form_zone_name,
            })
    return render(request, 'course/timeslot_edit_form.html', {
        'form': form,
        'course': course,
        'slot': slot,
        'booked_count': booked_count,
        'current_when': current_when,
        'form_action': reverse('course:timeslot_edit', args=[slot.pk]),
        'next_url': next_url,
    })


# for students to view their bookings
@login_required(login_url='my_login')
def my_bookings(request):
    s_bookings = list(
    Booking.objects
    .filter(student=request.user)
    .select_related('timeslot', 'timeslot__course', 'timeslot__course__teacher')
    .order_by('-timeslot__start_time')
    )

    now = timezone.now()

    upcoming_bookings = []
    completed_bookings = []
    canceled_bookings = []

    for b in s_bookings:
       status = b.status.strip().lower()
       b.can_cancel = (
        status == "confirmed" and
        b.timeslot.start_time > now + timedelta(hours=24)
       )
       if status == "confirmed" and b.timeslot.start_time >= now:
           upcoming_bookings.append(b)
       elif status == "confirmed" and b.timeslot.start_time < now:
           completed_bookings.append(b)
       elif status == "canceled":
           canceled_bookings.append(b)

    return render(request, 'course/my_bookings.html', {
        'upcoming_bookings': upcoming_bookings,
        'completed_bookings': completed_bookings,
        'canceled_bookings': canceled_bookings,
        })


@require_POST
def set_student_timezone(request):
    try:
        data = json.loads(request.body)
    except json.JSONDecodeError:
        return JsonResponse(
            {"success": False, "error": "Invalid JSON."},
            status=400
        )
    timezone_name = data.get("timezone")
    if not timezone_name:
        return JsonResponse(
            {"success": False, "error": "Missing timezone."},
            status=400
        )
    try:
        ZoneInfo(timezone_name)
    except ZoneInfoNotFoundError:
        return JsonResponse(
            {"success": False, "error": "Invalid timezone."},
            status=400
        )
    request.session["student_timezone"] = timezone_name
    response = JsonResponse({"success": True, "timezone": timezone_name})
    # Stamp the detected zone into the viewer_timezone cookie from the
    # server side too, so a correction reported by the browser detector
    # sticks even if the page's own cookie write was shadowed by a
    # duplicate cookie or blocked — the server readers (middleware and
    # timezone_utils) prefer this cookie over the session value.
    response.set_cookie(
        "viewer_timezone", timezone_name,
        max_age=365 * 24 * 60 * 60, path="/", samesite="Lax")
    return response





# for teachers to view bookings for their courses
@login_required(login_url='my_login')
def teacher_bookings(request):
    t_bookings = (Booking.objects.filter(timeslot__course__teacher=request.user).select_related('timeslot__course', 'timeslot', 'student').order_by('-created_at'))
    now = timezone.now()
    for b in t_bookings:
        b.can_cancel = (b.status.lower() == "confirmed" and b.timeslot.start_time > now + timedelta(hours=24))
    return render(request, 'course/teacher_bookings.html', {
        'bookings': t_bookings,
    })



@login_required(login_url='my_login')
def add_to_cart(request, pk):
    slot = get_object_or_404(TimeSlot, pk=pk)
    if not slot.is_available:
        messages.error(request, "This time slot is no longer available.")
        return redirect('course:weekly_schedule', pk=slot.course.pk)
    cart = request.session.get('cart', [])
    if pk not in cart:
        cart.append(pk)
        request.session['cart'] = cart
        request.session.modified = True
        messages.success(request, "Time slot added to cart.")
    else:
        messages.info(request, "Time slot is already in your cart.")
    if request.user.is_staff or request.user == slot.course.teacher:
        messages.error(request, "Teachers/Managers cannot book class slots.")
        return redirect('course:weekly_schedule', pk=slot.course.pk)
    return redirect('course:view_cart')



@login_required(login_url='my_login')
def view_cart(request):
    cart = request.session.get('cart', [])
    slots = TimeSlot.objects.filter(pk__in=cart).select_related('course')
    total_amount = sum(slot.course.price for slot in slots)
    context = {
        'slots': slots,
        'total_amount': total_amount,
    }
    return render(request, 'course/cart.html', context)



@login_required(login_url='my_login')
def remove_from_cart(request, pk):
    cart = request.session.get('cart', [])
    cart = [int(x) for x in cart ]
    if pk in cart:
        cart.remove(pk)
        request.session['cart'] = cart
        request.session.modified = True
        messages.success(request, "Time slot removed from cart.")
    else:
        messages.info(request, "Time slot was not in your cart.")
    return redirect('course:view_cart')



@login_required(login_url='my_login')
def cart_checkout(request):
    blocked = purchase_blocked_response(request)
    if blocked is not None:
        return blocked
    cart = request.session.get("cart", [])
    if request.method != "POST":
        return redirect("course:view_cart")

    if not tutoring_consent_given(request):
        messages.error(request, "Please review and acknowledge the Terms of Service and FAQ before checkout.")
        return redirect("course:view_cart")

    if not cart:
        messages.error(request, "Your cart is empty.")
        return redirect("course:view_cart")
    # Make sure every cart value is a TimeSlot primary key.
    timeslot_ids = [str(item) for item in cart if item]
    slots = list(
        TimeSlot.objects
        .filter(pk__in=timeslot_ids)
        .select_related("course", "course__teacher")
    )
    if not slots:
        messages.error(request, "No valid classes were found in your cart.")
        return redirect("course:view_cart")
    # Check whether some cart items no longer exist.
    found_ids = {str(slot.pk) for slot in slots}
    missing_ids = [
        timeslot_id
        for timeslot_id in timeslot_ids
        if timeslot_id not in found_ids
    ]
    if missing_ids:
        logger.warning(
            "The following cart TimeSlot IDs were not found: %s",
            missing_ids,
        )
    student_timezone_name, student_tz = get_student_timezone(request)
    line_items = []

    for slot in slots:
        student_time_text = format_class_time(
            slot.start_time, slot.end_time, student_tz,
        )
        line_items.append(
            {
                "price_data": {
                    "currency": "usd",
                    "unit_amount": int(slot.course.price * 100),
                    "product_data": {
                        "name": (
                            f"{slot.course.title} - "
                            f"{student_time_text}"
                        ),
                    },
                },
                "quantity": 1,
            }
        )
    domain = request.build_absolute_uri("/").rstrip("/")
    # Record the Terms/FAQ acknowledgement before handing off to Stripe,
    # so the manager Acknowledgements page shows the tutoring record.
    record_tutoring_consent(request)
    try:
        order_reference = uuid.uuid4().hex
        checkout_session = stripe.checkout.Session.create(
            payment_method_types=["card"],
            mode="payment",
            customer_email=request.user.email or None,
            line_items=line_items,

            payment_intent_data={
                "transfer_group": order_reference,
                "metadata": {
                    "order_reference": order_reference,
                    "timeslot_ids": ",".join(
                        str(slot.pk) for slot in slots
                    ),
                    "user_id": str(request.user.pk),
                },
            },
            metadata={
                "timeslot_ids": ",".join(
                    str(slot.pk) for slot in slots
                ),
                "user_id": str(request.user.pk),
                "order_reference": order_reference,
            },
            success_url=(
                domain
                + reverse("course:cart_payment_success")
                + "?session_id={CHECKOUT_SESSION_ID}"
            ),
            cancel_url=(
                domain
                + reverse("course:cart_payment_cancel")
            ),
        )
    except stripe.error.StripeError:
        logger.exception(
            "Stripe Checkout Session creation failed for user %s",
            request.user.pk,
        )
        messages.error(
            request,
            "We could not start the payment. Please try again.",
        )
        return redirect("course:view_cart")
    # Do not clear the cart here.
    # Clear it only after the booking has been saved successfully.
    return redirect(checkout_session.url, permanent=False)



import logging
logger = logging.getLogger(__name__)

@login_required(login_url='my_login')
def cart_payment_success(request):
    session_id = request.GET.get("session_id")
    if not session_id:
        messages.error(request, "Missing payment session.")
        return redirect("course:course_list")
    try:
        stripe_session = stripe.checkout.Session.retrieve(session_id)
    except stripe.error.StripeError:
        logger.exception(
            "Could not retrieve Stripe session %s",
            session_id,
        )
        messages.error(
            request,
            "We could not verify your payment.",
        )
        return redirect("course:course_list")
    # Do not save a booking unless Stripe confirms payment.
    if stripe_session.payment_status != "paid":
        logger.warning(
            "Stripe session %s is not paid. Payment status: %s",
            session_id,
            stripe_session.payment_status,
        )
        messages.error(
            request,
            "Your payment has not been confirmed.",

        )
        return redirect("course:view_cart")
    metadata = stripe_session.metadata or {}
    try:
        stripe_user_id = str(metadata["user_id"]).strip()
    except (KeyError, TypeError, AttributeError):
        stripe_user_id = ""
    current_user_id = str(request.user.pk)
    if stripe_user_id != current_user_id:
        logger.error(
            "Stripe session user mismatch. Session user=%s, "
            "logged-in user=%s, session=%s",
            stripe_user_id,
            current_user_id,
            session_id,
        )
        messages.error(
            request,
            "This payment session does not belong to your account.",
        )
        return redirect("course:course_list")
    try:
        timeslot_value = str(metadata["timeslot_ids"]).strip()
    except (KeyError, TypeError):
        timeslot_value = ""
    if not timeslot_value:
        logger.error(
            "Stripe session %s has no timeslot_ids metadata. "
            "Metadata: %s",
            session_id,
            dict(metadata),
        )
        messages.error(
            request,
            "Payment was successful, but no class time slots were found. "
            "Please contact PandaSpeak Support.",
        )
        return redirect("course:course_list")

    try:
        student, processed_bookings, timeslot_ids = (
            create_paid_bookings_from_session(stripe_session)
        )
        if student.pk != request.user.pk:
            logger.error(
                "Stripe session user mismatch. Session user=%s, "
                "logged-in user=%s, session=%s",
                student.pk,
                request.user.pk,
                session_id,
            )
            messages.error(
                request,
                "This payment session does not belong to your account.",
            )
            return redirect("course:course_list")
        
    except Exception:
        logger.exception(
            "Booking creation failed after successful payment. "
            "Stripe session=%s, user=%s, timeslots=%s",
            session_id,
            request.user.pk,
            timeslot_ids,
        )
        messages.error(
            request,
            "Your payment was successful, but the booking could not "
            "be saved. Please contact PandaSpeak Support.",
        )
        return redirect("course:course_list")

    # Clear the cart only after the transaction finishes successfully.
    request.session["cart"] = []
    request.session.modified = True

    teacher_totals = {}

    for booking in processed_bookings:
        slot = booking.timeslot
        course = slot.course
        teacher = course.teacher

        if not teacher.email:
            continue
        teacher_timezone_name, teacher_tz = get_teacher_timezone(course)
        teacher_time_text = format_class_time(
            slot.start_time, slot.end_time, teacher_tz
        )
        try:
            send_mail(
                "New Class Booking Confirmed",
                (
                    f"Dear {teacher.get_full_name()},\n\n"
                    "A new booking has been confirmed for your course "
                    f"'{booking.timeslot.course.title}'.\n\n"
                    f"Student: {request.user.get_full_name()}\n"
                    f"Time: {teacher_time_text}\n"
                    f"Time Zone: {teacher_timezone_name}\n"
                    f"Student Contact Email: {request.user.email}\n\n"
                    "Please contact the student within 24 hours to "
                    "proceed with the class arrangements.\n\n"
                    "Best regards,\n"
                    "PandaSpeak Support Team"
                ),
                settings.DEFAULT_FROM_EMAIL,
                [teacher.email],
                fail_silently=False,
            )
        except Exception:
            logger.exception(
                "Teacher confirmation email failed. Booking ID=%s",
                booking.pk,
            )
    student_timezone_name, student_tz = get_student_timezone(request)
    lines = []

    for booking in processed_bookings:
        slot = booking.timeslot
        teacher = slot.course.teacher
        student_time_text = format_class_time(
            slot.start_time, slot.end_time, student_tz
        )
        lines.append(
            f"Course: {slot.course.title}\n"
            f"Time: {student_time_text}\n"
            f"Time Zone: {student_timezone_name}\n"
            f"Instructor:{teacher.get_full_name()}\n"
        )

    if request.user.email:
        try:
            send_mail(
                "Your Class Booking Confirmation",
                (
                    f"Dear {request.user.get_full_name()},\n\n"
                    "Your payment was successful and the following "
                    "classes have been booked:\n\n"
                    f"{chr(10).join(lines)}\n"
                    "The teacher will contact you shortly to proceed "
                    "with the class arrangements.\n\n"
                    "If the teacher does not contact you within "
                    "24 hours, please contact us so we can assist you.\n\n"
                    "Best regards,\n"
                    "PandaSpeak Support Team"
                ),
                settings.DEFAULT_FROM_EMAIL,
                [request.user.email],
                fail_silently=False,
            )
        except Exception:
            logger.exception(
                "Student confirmation email failed. User ID=%s, "
                "Stripe session=%s",
                request.user.pk,
                session_id,
            )
    messages.success(
        request,
        "Payment successful. Your classes have been booked!",
    )
    return redirect("course:course_list")



@login_required(login_url="my_login")
def stripe_connect_onboard(request):
    teacher = request.user
    # Only teachers should connect a Stripe account
    if not getattr(teacher, "is_teacher", False):
        messages.error(request, "Only teachers can connect a Stripe account.")
        return redirect("course:course_list")
    # Existing connected teachers may refresh onboarding without re-accepting.
    if not teacher.stripe_account_id:
        if request.method != "POST" or request.POST.get("accept_teacher_connect_terms") != "yes":
            messages.error(request, "Please review and acknowledge the teacher payout terms before connecting Stripe.")
            return redirect("teacher_dashboard")
        from django.utils import timezone as django_timezone
        teacher.stripe_connect_terms_accepted_at = django_timezone.now()
        teacher.stripe_connect_terms_version = "2026-10-10"
        teacher.save(update_fields=["stripe_connect_terms_accepted_at", "stripe_connect_terms_version"])
    try:
        # Create the connected account only once
        if not teacher.stripe_account_id:
            account = stripe.Account.create(
              type="express",
                country="US",
                email=teacher.email,
                capabilities={
                    "card_payments": {"requested": True},
                    "transfers": {"requested": True},
                },
                metadata={
                    "teacher_id": str(teacher.pk),
                },
            )
            teacher.stripe_account_id = account.id
            teacher.save(update_fields=["stripe_account_id"])
        # Stripe Account Links expire and can only be used once,
        # so create a new link every time this view is opened.
        account_link = stripe.AccountLink.create(
            account=teacher.stripe_account_id,
            refresh_url=request.build_absolute_uri(
                reverse("course:stripe_connect_refresh")
            ),
            return_url=request.build_absolute_uri(
                reverse("course:stripe_connect_return")
            ),
            type="account_onboarding",
        )
        return redirect(account_link.url)
    except stripe.error.StripeError:
        logger.exception(
            "Stripe Connect onboarding failed for teacher %s",
            teacher.pk,
        )
        messages.error(
            request,
            "Stripe could not start the account setup. Please try again.",
        )
        return redirect("teacher_dashboard")


@login_required(login_url="my_login")
def stripe_connect_refresh(request):
    return redirect("course:stripe_connect_onboard")


@login_required(login_url="my_login")
def stripe_connect_return(request):
    teacher = request.user
    if not teacher.stripe_account_id:
        messages.error(request, "No Stripeaccount was found.")
        return redirect("teacher_dashboard")
    try:
        account = stripe.Account.retrieve(teacher.stripe_account_id)
        if account.details_submitted:
            messages.success(request,"Your Stripe account information was submitted successfully.",)
        else:
            messages.warning(request,"Your Stripe account setup is not complete yet.",)
    except stripe.error.StripeError:
        logger.exception("Could not retrieve connected account for teacher %s", teacher.pk)
        messages.error(request,"Stripe account status could not be checked.",)
    return redirect("teacher_dashboard")


def create_paid_bookings_from_session(session):

    session_id = getattr(session, "id", None)

    payment_intent_id = getattr(session, "payment_intent", None)

    metadata = getattr(session, "metadata", None)

    user_id = str(

        getattr(metadata, "user_id", "") or ""

    ).strip()

    timeslot_value = str(

        getattr(metadata, "timeslot_ids", "") or ""

    ).strip()

    if not session_id:

        raise ValueError("Stripe session has no session ID.")

    if not payment_intent_id:

        raise ValueError(

            f"Stripe session {session_id} has no PaymentIntent."

        )

    if not user_id:

        raise ValueError(

            f"Stripe session {session_id} has no user_id metadata."

        )

    if not timeslot_value:

        raise ValueError(

            f"Stripe session {session_id} has no timeslot_ids metadata."

        )

    timeslot_ids = [
        value.strip()
        for value in timeslot_value.split(",")
        if value.strip()
    ]
    User = get_user_model()

    try:
        student = User.objects.get(pk=user_id)
    except User.DoesNotExist as exc:
        raise ValueError(
            f"Student {user_id} was not found."
        ) from exc

    processed_bookings = []
    with transaction.atomic():

        slots = list(
            TimeSlot.objects
            .select_for_update()
            .filter(pk__in=timeslot_ids)
            .select_related("course", "course__teacher")
        )

        slot_map = {
            str(slot.pk): slot
            for slot in slots
        }

        missing_ids = [
            timeslot_id
            for timeslot_id in timeslot_ids
            if timeslot_id not in slot_map
        ]

        if missing_ids:
            raise ValueError(
                f"Missing TimeSlot IDs: {missing_ids}"
            )

        for timeslot_id in timeslot_ids:
            slot = slot_map[timeslot_id]
            booking, created = Booking.objects.get_or_create(
                student=student,
                timeslot=slot,
                defaults={
                    "status": "confirmed",
                    "stripe_payment_intent_id": payment_intent_id,
                    "stripe_session_id": session_id,
                    "paid_at": timezone.now(),
                    "canceled_at": None,
                    "is_refunded": False,
                },
            )

            if not created:
                booking.status = "confirmed"
                booking.stripe_payment_intent_id = payment_intent_id
                booking.stripe_session_id = session_id
                booking.paid_at = booking.paid_at or timezone.now()
                booking.canceled_at = None
                booking.is_refunded = False
                booking.save(
                    update_fields=[
                        "status",
                        "stripe_payment_intent_id",
                        "stripe_session_id",
                        "paid_at",
                        "canceled_at",
                        "is_refunded",
                    ]
                )
            processed_bookings.append(booking)
    return student, processed_bookings, timeslot_ids


def process_teacher_transfers(session):
    session_id = getattr(session, "id", None)
    payment_intent_id = getattr(session, "payment_intent", None)
    metadata = getattr(session, "metadata", None)

    if not payment_intent_id:
        raise ValueError(f"No PaymentIntent found for Stripe Session {session_id}")
    timeslot_value = str(getattr(metadata, "timeslot_ids", "") or "").strip()

    if not timeslot_value:
        raise ValueError(f"No timeslot_ids found for Stripe Session {session_id}")
    
    timeslot_ids = [value.strip() for value in timeslot_value.split(",") if value.strip()]

    slots = list(TimeSlot.objects.filter(pk__in=timeslot_ids).select_related("course","course__teacher"))

    if not slots:
        raise ValueError(f"No TimeSlots found for Stripe Session {session_id}")

    payment_intent = stripe.PaymentIntent.retrieve(payment_intent_id, expand=["latest_charge"],)
    latest_charge = getattr(payment_intent, "latest_charge", None)

    if isinstance(latest_charge, str):
        charge_id = latest_charge
    elif latest_charge:
        charge_id = getattr(latest_charge, "id", None)
    else:
        charge_id = None

    if not charge_id:
        raise ValueError(f"No Stripe charge found for PaymentIntent" f"{payment_intent_id}")
    
    payment_intent_metadata = getattr(payment_intent, "metadata", None)
    order_reference =  (
        getattr(metadata, "order_reference", None)
        or getattr(
            payment_intent_metadata, "order_reference", None
        )
    )
    commission_percent = Decimal(str(getattr(settings,"PANDASPEAK_COMMISSION_PERCENT", 20)))

    if commission_percent < 0 or commission_percent >= 100:
        raise ValueError(f"PANDASPEAK_COMMISSION_PERCENT must be between 0 and 100. Current value: {commission_percent}")
    
    teacher_totals = {}

    for slot in slots:
        teacher = slot.course.teacher
        teacher_id = teacher.pk

        if teacher_id not in teacher_totals:
            teacher_totals[teacher_id] = {
                "teacher": teacher,
                "gross_amount": Decimal("0.00"),
                "timeslot_ids": [],
            }
        teacher_totals[teacher_id]["gross_amount"] += (slot.course.price)
        
        teacher_totals[teacher_id]["timeslot_ids"].append(str(slot.pk))
    for teacher_id, teacher_data in teacher_totals.items():
        teacher = teacher_data["teacher"]
        gross_amount = teacher_data["gross_amount"]
        if not teacher.stripe_account_id:
            raise ValueError(f"Teacher {teacher_id} has no connected" f" Stripe account. Cannot transfer funds.")
        
        platform_fee = (gross_amount * commission_percent / Decimal("100")).quantize(
            Decimal("0.01"),
            rounding=ROUND_HALF_UP,
        )
        teacher_amount = gross_amount - platform_fee
        transfer_amount_cents = int(
            teacher_amount * Decimal("100")
        )

        if transfer_amount_cents <= 0:
            raise ValueError(f"Calculated transfer for teacher " f"{teacher_id} is not positive.")
        
        transfer = stripe.Transfer.create(
            amount=transfer_amount_cents,
            currency="usd",
            destination=teacher.stripe_account_id,
            source_transaction=charge_id,
            transfer_group=order_reference,
            metadata={
                "checkout_session_id": session_id,
                "payment_intent_id": payment_intent_id,
                "teacher_id": str(teacher_id),
                "timeslot_ids": ",".join(teacher_data["timeslot_ids"]),
                "gross_amount": str(gross_amount),
                "platform_fee": str(platform_fee),
                "teacher_amount": str(teacher_amount),
                "commission_percent": str(commission_percent),
            },

            idempotency_key=(f"pandaspeak-transfer-" f"{session_id}-{teacher_id}"),
        )
        for timeslot_id in teacher_data["timeslot_ids"]:
            booking = Booking.objects.filter(
                timeslot_id=timeslot_id,
                stripe_session_id=session_id,
                stripe_payment_intent_id=payment_intent_id,
            ).first()
            print("saving transfer:",
                  "session_id:", session_id,
                  "payment_intent_id:", payment_intent_id,
                  "timeslot_id:", timeslot_id,
                  "transfer_id:", transfer.id)
            if not booking:
                logger.warning(
                    "Booking not found while saving transfer ID. "
                    "PaymentIntent=%s, timeslot=%s, session=%s",
                    payment_intent_id,
                    timeslot_id,
                    session_id,
                )
                continue
            class_price = Decimal(str(booking.timeslot.course.price))
            class_teacher_amount_cents = int(
                (
                    class_price
                    * (Decimal("100") - commission_percent)
                ).quantize(
                    Decimal("0.01"),
                    rounding=ROUND_HALF_UP,
                )
            )
            booking.stripe_transfer_id = transfer.id
            booking.teacher_transfer_amount_cents = class_teacher_amount_cents
            booking.save(
                update_fields=[
                    "stripe_transfer_id",
                    "teacher_transfer_amount_cents",
                ]
            )
        logger.info((
            "teacher transfer completed. "
            "Session=%s, teacher=%s, gross=%s, "
            "platform_fee=%s, teacher_amount=%s, "
            "transfer=%s"
        ),
        session_id,
        teacher_id,
        gross_amount,
        platform_fee,
        teacher_amount,
        transfer.id,)



@csrf_exempt
def stripe_webhook(request):
    if request.method != "POST":
        return HttpResponse(status=405)
    payload = request.body
    signature = request.META.get("HTTP_STRIPE_SIGNATURE")
    if not signature:
        return HttpResponse(status=400)
    try:
        event = stripe.Webhook.construct_event(
           payload=payload,
            sig_header=signature,
            secret=settings.STRIPE_WEBHOOK_SECRET,
        )
    except ValueError:
        # Stripe sent an invalid payload.
        return HttpResponse(status=400)
    except stripe.error.SignatureVerificationError:
        # The signing secret or Stripe signature did not match.
        return HttpResponse(status=400)
    if event["type"] == "checkout.session.completed":
        session = event["data"]["object"]
        session_id = getattr(session, "id", None)
        payment_status = getattr(session, "payment_status", None)
        print("checkout completed event")
        logger.info(
            "Checkout completed: session=%s, payment_status=%s",
            session_id,
            payment_status,
        )
        if payment_status == "paid":
            try:
                print("creating bookings")
                create_paid_bookings_from_session(session)
                print("calling transfers")
                process_teacher_transfers(session)
            except Exception:
                logger.exception(
                    "Failed to process teacher transfers for session %s",
                    session_id,
                )
                return HttpResponse(status=500)
    print("webhook received")
    return HttpResponse(status=200)




# cancel a booking
@login_required(login_url='my_login')
def cancel_booking(request, pk):
    booking = get_object_or_404(Booking, pk=pk)
    is_student = booking.student_id == request.user.id
    is_teacher = booking.timeslot.course.teacher_id == request.user.id
    if not (is_student or is_teacher):
        messages.error(request, "You do not have permission to cancel this booking.")
        return redirect('course:my_bookings')
    
    # prevent cancel too close to start time
    if booking.timeslot.start_time <= timezone.now() + timezone.timedelta(hours=24):
        messages.error(request, "Cannot cancel booking less than 24 hours before start time.")
        return redirect('course:my_bookings')

    slot = booking.timeslot
    student = booking.student
    teacher = slot.course.teacher
    student_timezone_name, student_tz = get_student_timezone(request)
    teacher_timezone_name, teacher_tz = get_teacher_timezone(slot.course)
    student_time_text = format_class_time(
        slot.start_time, slot.end_time, student_tz
    )
    teacher_time_text = format_class_time(
        slot.start_time, slot.end_time, teacher_tz
    )
    
    try:
        if booking.stripe_payment_intent_id and not booking.is_refunded:
            # Full price paid by the student for this one class.
            refund_amount_cents = int(
                booking.timeslot.course.price * Decimal("100")
            )
            # PandaSpeak commission percentage.
            commission_percent = Decimal(
                str(
                    getattr(
                        settings,
                        "PANDASPEAK_COMMISSION_PERCENT",
                        20,
                    )
                )
            )
            # Amount originally transferred to the teacher.
            teacher_amount_cents = int(
                (
                    booking.timeslot.course.price
                    * (
                        Decimal("100") - commission_percent
                    )
                    / Decimal("100")
                ).quantize(
                    Decimal("0.01"),
                    rounding=ROUND_HALF_UP,
                )
                * Decimal("100")
            )
            # Refund only this canceled class to the student.
            refund = stripe.Refund.create(
                payment_intent=booking.stripe_payment_intent_id,
                amount=refund_amount_cents,
                reason="requested_by_customer",
                metadata={
                    "booking_id": str(booking.pk),
                    "timeslot_id": str(booking.timeslot_id),
                    "course_id": str(
                        booking.timeslot.course_id
                    ),
                },
                idempotency_key=(
                    f"booking-refund-{booking.pk}"
                ),
            )
            # Reverse only this class's teacher payment.
            if booking.stripe_transfer_id:
                stripe.Transfer.create_reversal(
                    booking.stripe_transfer_id,
                    amount=teacher_amount_cents,
                    metadata={
                        "booking_id": str(booking.pk),
                        "refund_id": refund.id,
                        "reason": "class_canceled",
                    },
                    idempotency_key=(
                        f"booking-transfer-reversal-{booking.pk}"
                    ),
                )
            booking.is_refunded = True
            booking.save(update_fields=["is_refunded"])
    except stripe.error.StripeError as e:
        logger.exception(
            "Refund failed for booking %s",
            booking.pk,
        )
        messages.error(
            request,
            f"Refund failed: {str(e)}. Please contact support."
        )
        return redirect("course:my_bookings")

    
    booking.cancel()
    if student.email:
        send_mail(
            "Your Class Booking Has Been Cancelled",
            (
                f"Dear {student.first_name} {student.last_name},\n\n"
                f"Your booking for the class '{slot.course.title}' scheduled on {student_time_text} ({student_timezone_name}) has been successfully cancelled.\n\n"
                f"A refund has been initiated and should be processed within 5-10 business days depending on your bank.\n\n"
                f"In any event if you do not see the refund in your account within 10 business days, please contact us immediately so we can assist you.\n\n"
                f"Best regards, \n"
                f"PandaSpeak Support Team"
            ),
            settings.DEFAULT_FROM_EMAIL,
            [student.email],
            fail_silently=False,
        )
    if teacher.email:
        send_mail(
            "A Class Booking Has Been Cancelled",
            (
                f"Dear {teacher.get_full_name()},\n\n"
                f"The booking for your class '{slot.course.title}' scheduled on {teacher_time_text} ({teacher_timezone_name}) has been cancelled by the student.\n\n"
                f"Best regards, \n"
                f"PandaSpeak Support Team"
            ),
            settings.DEFAULT_FROM_EMAIL,
            [teacher.email],
            fail_silently=False,
        )
    messages.success(request, "Booking has been cancelled.")
    return redirect('course:my_bookings' if is_student else 'course:teacher_bookings')





@login_required(login_url='my_login')
def cart_payment_cancel(request):
    messages.info(request, "Payment was cancelled.")
    return render(request, 'course/payment_cancel.html')




