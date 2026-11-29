from django.contrib import messages
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.paginator import Paginator
from django.db import models, transaction
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.dateparse import parse_date
from django.utils.html import format_html, format_html_join
from django.utils.http import url_has_allowed_host_and_scheme, urlencode
from django.views.decorators.http import require_GET, require_POST

from core.accounts.permission_utils import user_has_route_permission
from core.audit.services import log_action
from core.common.popup import popup_json_response, render_popup_form
from core.common.private_media import private_media_response
from core.common.templatetags.user_formatting import user_date

from .day_end_service import BranchDayService
from .forms import (
    BranchForm,
    BranchHolidayForm,
    CenterForm,
    DayEndCloseForm,
    DayEndReopenForm,
    GroupForm,
    MemberForm,
    MemberKYCForm,
    MemberStatusForm,
    StaffForm,
)
from .member_service import MemberService
from .models import Branch, BranchHoliday, Center, Group, Member, MemberKYC, Staff
from .service import BranchReadService, BranchWriteService

# Create your views here.


def _serialize_branch(branch, request):
    branch_id = branch.get('id') if isinstance(branch, dict) else branch.id
    actions = []
    if user_has_route_permission(request.user, 'Module_Branch_edit_branch'):
        actions.append(format_html(
            '<a href="{}?popup=1" data-popup data-popup-title="Edit branch">Edit</a>',
            reverse('branch:Module_Branch_edit_branch', args=[branch_id]),
        ))
    if user_has_route_permission(request.user, 'Module_Branch_delete_branch'):
        actions.append(format_html(
            '<a href="{}" data-confirm data-confirm-title="Delete branch" '
            'data-confirm-message="Delete this branch? This action cannot be undone." '
            'data-confirm-button="Delete">Delete</a>',
            reverse('branch:Module_Branch_delete_branch', args=[branch_id]),
        ))
    action_html = format_html_join(' | ', '{}', ((action,) for action in actions))

    if isinstance(branch, dict):
        return {
            'id': branch.get('id'),
            'name': branch.get('name'),
            'code': branch.get('code'),
            'is_active': 'Active' if branch.get('is_active') else 'Inactive',
            'created_by': branch.get('created_by'),
            'created_at': user_date(branch.get('created_at'), request.user_preference),
            'updated_by': branch.get('updated_by'),
            'updated_at': user_date(branch.get('updated_at'), request.user_preference),
            'actions': action_html
        }

    return {
        'id': branch.id,
        'name': branch.name,
        'code': branch.code,
        'is_active': 'Active' if branch.is_active else 'Inactive',
        'created_by': branch.created_by_name if branch.created_by else None,
        'created_at': user_date(branch.created_at, request.user_preference),
        'updated_by': branch.updated_by_name if branch.updated_by else None,
        'updated_at': user_date(branch.updated_at, request.user_preference),
        'actions': action_html
    }



def index(request):
    data = BranchReadService(request).all()
    sort_fields = {
        'name': 'name',
        'code': 'code',
        'created_by': 'created_by__username',
        'created_at': 'created_at',
        'updated_by': 'updated_by__username',
        'updated_at': 'updated_at',
    }
    sort_field = sort_fields.get(request.GET.get('sidx'), 'name')
    if request.GET.get('sord') == 'desc':
        sort_field = f'-{sort_field}'
    data = data.order_by(sort_field, 'pk')
    try:
        rows = min(max(int(request.GET.get('rows', 20)), 1), 200)
    except (TypeError, ValueError):
        rows = 20
    paginator = Paginator(data, rows)
    page_obj = paginator.get_page(request.GET.get('page', 1))

    if request.GET.get('ajax'):
        return JsonResponse({
            'rows': [_serialize_branch(item, request) for item in page_obj.object_list],
            'page': page_obj.number,
            'total': paginator.num_pages,
            'records': paginator.count,
        })

    return render(request, 'branch/index.html', {
        'list_title': 'Branches',
        'grid_url': request.path,
        'initial_page_text': f'Page {page_obj.number} of {paginator.num_pages}',
        'add_url': (
            reverse('branch:Module_Branch_add_branch')
            if user_has_route_permission(request.user, 'Module_Branch_add_branch')
            else ''
        ),
        'add_title': 'Create branch',
        'list_filters': [
            {
                'name': 'name', 'label': 'Branch name',
                'value': request.GET.get('name', ''), 'placeholder': 'Name',
            },
            {
                'name': 'code', 'label': 'Code',
                'value': request.GET.get('code', ''), 'placeholder': 'Branch code',
            },
        ],
        'list_columns': [
            {'name': 'name', 'label': 'Branch name', 'width': 240},
            {'name': 'code', 'label': 'Code', 'width': 100},
            {'name': 'is_active', 'label': 'Status', 'width': 90},
            {'name': 'created_by', 'label': 'Created by', 'width': 130, 'hidden': True},
            {'name': 'created_at', 'label': 'Created at', 'width': 150, 'hidden': True},
            {'name': 'updated_by', 'label': 'Updated by', 'width': 130, 'hidden': True},
            {'name': 'updated_at', 'label': 'Updated at', 'width': 150, 'hidden': True},
            {'name': 'actions', 'label': 'Actions', 'width': 130, 'sortable': False},
        ],
    })


@require_GET
def quick_search(request):
    query = request.GET.get('q', '').strip()[:80]
    member_access = user_has_route_permission(request.user, 'Module_Members_list')
    savings_access = user_has_route_permission(request.user, 'Module_Savings_accounts')
    loan_access = user_has_route_permission(request.user, 'Module_Loans_applications')
    if not (member_access or savings_access or loan_access):
        raise PermissionDenied

    encoded_query = urlencode({'q': query})
    results = []
    if len(query) >= 2:
        if member_access:
            members = Member.objects.select_related('branch').filter(
                models.Q(member_code__icontains=query)
                | models.Q(first_name__icontains=query)
                | models.Q(last_name__icontains=query)
            ).order_by('member_code')[:10]
            member_detail_allowed = user_has_route_permission(
                request.user, 'Module_Members_detail'
            )
            for member in members:
                url = (
                    reverse('branch:Module_Members_detail', args=[member.pk])
                    if member_detail_allowed
                    else f'{reverse("branch:Module_Members_list")}?{encoded_query}'
                )
                results.append({
                    'category': 'Member',
                    'label': f'{member.member_code} — {member.full_name}',
                    'detail': member.branch.name,
                    'url': url,
                })

        if savings_access:
            from core.savings.models import SavingsAccount

            accounts = SavingsAccount.objects.select_related(
                'branch', 'member', 'group'
            ).filter(
                models.Q(account_number__icontains=query)
                | models.Q(member__member_code__icontains=query)
                | models.Q(member__first_name__icontains=query)
                | models.Q(member__last_name__icontains=query)
                | models.Q(group__name__icontains=query)
            ).order_by('account_number')[:10]
            statement_allowed = user_has_route_permission(
                request.user, 'Module_Savings_statement'
            )
            for account in accounts:
                url = (
                    reverse('savings:Module_Savings_statement', args=[account.pk])
                    if statement_allowed
                    else f'{reverse("savings:Module_Savings_accounts")}?{encoded_query}'
                )
                results.append({
                    'category': 'Savings account',
                    'label': account.account_number,
                    'detail': (
                        account.member.full_name
                        if account.member_id
                        else account.group.name
                    ),
                    'url': url,
                })

        if loan_access:
            from core.loans.models import LoanApplication

            applications = LoanApplication.objects.select_related(
                'member', 'branch', 'loan'
            ).filter(
                models.Q(reference_number__icontains=query)
                | models.Q(member__member_code__icontains=query)
                | models.Q(member__first_name__icontains=query)
                | models.Q(member__last_name__icontains=query)
            ).order_by('-created_at')[:10]
            statement_allowed = user_has_route_permission(
                request.user, 'Module_Loans_statement'
            )
            for application in applications:
                if statement_allowed and hasattr(application, 'loan'):
                    url = reverse(
                        'loans:Module_Loans_statement',
                        args=[application.loan.pk],
                    )
                else:
                    url = reverse('loans:Module_Loans_applications')
                results.append({
                    'category': 'Loan',
                    'label': application.reference_number or f'Application {application.pk}',
                    'detail': application.member.full_name,
                    'url': url,
                })

    return render(request, 'quick_search.html', {
        'query': query,
        'search_results': results,
    })



def add(request):
    form = BranchForm(request.POST or None, request=request)
    if request.method == 'POST' and form.is_valid():
        try:
            instance = form.save(commit=False)
            branch = BranchWriteService(request).create({
                field: getattr(instance, field)
                for field in form.Meta.fields
            })
        except ValidationError as error:
            form.add_error(None, error)
        else:
            log_action(
                'Create',
                'Branch',
                branch.pk,
                new_values={
                    'name': branch.name,
                    'code': branch.code,
                    'branch_type': branch.branch_type,
                    'parent_id': branch.parent_id,
                },
                branch_id=branch.pk,
            )
            message = f"'{branch.name}' was created successfully."
            response = popup_json_response(
                request, message=message, data={'id': branch.pk}
            )
            if response is not None:
                return response
            messages.success(request, message)
            return redirect('branch:Module_Branch_index_branch')
    return render_popup_form(request, 'branch/add.html', {'form': form})


def edit(request, pk):
    branch = get_object_or_404(BranchReadService(request)._scoped_queryset(), pk=pk, is_active=True)
    form = BranchForm(request.POST or None, instance=branch, request=request)
    if request.method == 'POST' and form.is_valid():
        instance = form.save(commit=False)
        instance.updated_by = request.user
        old_values = {
            'name': branch.name,
            'code': branch.code,
            'branch_type': branch.branch_type,
            'parent_id': branch.parent_id,
        }
        try:
            updated = BranchWriteService(request).update(
                pk,
                {field: getattr(instance, field) for field in form.Meta.fields},
            )
        except ValidationError as error:
            form.add_error(None, error)
        else:
            if updated:
                log_action(
                    'Update',
                    'Branch',
                    updated.pk,
                    old_values=old_values,
                    new_values={
                        'name': updated.name,
                        'code': updated.code,
                        'branch_type': updated.branch_type,
                        'parent_id': updated.parent_id,
                    },
                    branch_id=updated.pk,
                )
                message = f"'{updated.name}' was updated successfully."
                response = popup_json_response(
                    request, message=message, data={'id': updated.pk}
                )
                if response is not None:
                    return response
                messages.success(request, message)
                return redirect('branch:Module_Branch_index_branch')
            return JsonResponse({'success': False, 'message': 'Branch not found.'}, status=404)
    return render_popup_form(
        request, 'branch/add.html', {'pk': pk, 'form': form, 'branch': branch}
    )



@require_POST
def delete(request, pk):
    try:
        branch = BranchWriteService(request).delete(pk)
    except ValidationError as error:
        message = '; '.join(error.messages)
        if request.headers.get('x-requested-with') == 'XMLHttpRequest':
            return JsonResponse({'success': False, 'message': message}, status=400)
        messages.error(request, message)
        return redirect('branch:Module_Branch_index_branch')
    if not branch:
        message = f"Failed to delete branch '{pk}'."
        if request.headers.get('x-requested-with') == 'XMLHttpRequest':
            return JsonResponse({'success': False, 'message': message}, status=400)
        messages.error(request, message)
        return redirect('branch:Module_Branch_index_branch')

    log_action(
        'Deactivate',
        'Branch',
        branch.pk,
        old_values={'is_active': True},
        new_values={'is_active': False},
        branch_id=branch.pk,
    )
    message = f"'{branch.name}' deleted successfully."
    if request.headers.get('x-requested-with') == 'XMLHttpRequest':
        return JsonResponse({'success': True, 'message': message})
    messages.success(request, f"✅ {message}")
    return redirect('branch:Module_Branch_index_branch')


@require_GET
def tree(request):
    allowed_ids = request.user.accessible_branch_ids(request.active_branch_id)
    branches = Branch.unscoped.filter(pk__in=allowed_ids, is_active=True).select_related('parent')
    return render(request, 'branch/tree.html', {'branches': branches})


@require_POST
def switch(request):
    raw_branch_id = request.POST.get('branch_id', '')
    if raw_branch_id:
        try:
            branch_id = int(raw_branch_id)
        except (TypeError, ValueError):
            return JsonResponse({'success': False, 'message': 'Select a valid branch.'}, status=400)
        if branch_id not in request.user.accessible_branch_ids():
            return JsonResponse({'success': False, 'message': 'You cannot access that branch.'}, status=403)
        request.session['active_branch_id'] = branch_id
    else:
        request.session.pop('active_branch_id', None)

    if request.headers.get('x-requested-with') == 'XMLHttpRequest':
        return JsonResponse({'success': True, 'message': 'Active branch changed.'})
    redirect_to = request.POST.get('next', '')
    if not url_has_allowed_host_and_scheme(redirect_to, allowed_hosts={request.get_host()}):
        redirect_to = reverse('branch:Module_Branch_index_branch')
    return redirect(redirect_to)


@require_GET
def member_list(request):
    queryset = Member.objects.select_related('branch', 'center', 'group').order_by('member_code')
    member_code = request.GET.get('code', '').strip()
    name = request.GET.get('name', '').strip()
    legacy_search = request.GET.get('q', '').strip()
    if member_code:
        queryset = queryset.filter(member_code__icontains=member_code)
    if name:
        queryset = queryset.filter(
            models.Q(first_name__icontains=name)
            | models.Q(last_name__icontains=name)
        )
    if legacy_search and not member_code and not name:
        queryset = queryset.filter(
            models.Q(member_code__icontains=legacy_search)
            | models.Q(first_name__icontains=legacy_search)
            | models.Q(last_name__icontains=legacy_search)
        )
    selected_status = request.GET.get('status', '')
    if selected_status in dict(Member.STATUS_CHOICES):
        queryset = queryset.filter(status=selected_status)
    sort_fields = {
        'member_code': 'member_code',
        'full_name': 'first_name',
        'phone': 'phone',
        'branch': 'branch__name',
        'center_group': 'center__name',
        'status': 'status',
    }
    sort_field = sort_fields.get(request.GET.get('sidx'), 'member_code')
    if request.GET.get('sord') == 'desc':
        sort_field = f'-{sort_field}'
    queryset = queryset.order_by(sort_field, 'pk')
    try:
        page_size = min(max(int(request.GET.get('rows', 20)), 1), 200)
    except (TypeError, ValueError):
        page_size = 20
    paginator = Paginator(queryset, page_size)
    page_obj = paginator.get_page(request.GET.get('page', 1))
    if request.GET.get('ajax'):
        rows = []
        can_view = user_has_route_permission(request.user, 'Module_Members_detail')
        can_edit = user_has_route_permission(request.user, 'Module_Members_edit')
        for member in page_obj.object_list:
            actions = []
            if can_view:
                actions.append(format_html(
                    '<a href="{}">View</a>',
                    reverse('branch:Module_Members_detail', args=[member.pk]),
                ))
            if can_edit:
                actions.append(format_html(
                    '<a href="{}?popup=1" data-popup data-popup-title="Edit member">Edit</a>',
                    reverse('branch:Module_Members_edit', args=[member.pk]),
                ))
            rows.append({
                'id': member.pk,
                'member_code': member.member_code,
                'full_name': member.full_name,
                'phone': f'••••{member.phone[-4:]}' if member.phone else '',
                'branch': member.branch.name,
                'center_group': ' / '.join(filter(None, [
                    member.center.name if member.center_id else '',
                    member.group.name if member.group_id else '',
                ])),
                'status': member.get_status_display(),
                'actions': format_html_join(' | ', '{}', ((action,) for action in actions)),
            })
        return JsonResponse({
            'rows': rows,
            'page': page_obj.number,
            'total': paginator.num_pages,
            'records': paginator.count,
        })

    return render(request, 'members/list.html', {
        'list_title': 'Members',
        'grid_url': request.path,
        'filter_layout': 'members',
        'initial_page_text': f'Page {page_obj.number} of {paginator.num_pages}',
        'add_url': (
            reverse('branch:Module_Members_add')
            if user_has_route_permission(request.user, 'Module_Members_add')
            else ''
        ),
        'add_title': 'Register member',
        'list_filters': [
            {
                'name': 'code', 'label': 'Member code',
                'value': member_code, 'placeholder': 'Member code',
            },
            {
                'name': 'name', 'label': 'Name',
                'value': name, 'placeholder': 'Member name',
            },
            {
                'name': 'status', 'label': 'Status', 'type': 'select',
                'value': selected_status, 'options': Member.STATUS_CHOICES,
            },
        ],
        'list_columns': [
            {'name': 'member_code', 'label': 'Member code', 'width': 130},
            {'name': 'full_name', 'label': 'Name', 'width': 200},
            {'name': 'phone', 'label': 'Phone', 'width': 110},
            {'name': 'branch', 'label': 'Branch', 'width': 170},
            {'name': 'center_group', 'label': 'Center / group', 'width': 180, 'hidden': True},
            {'name': 'status', 'label': 'Status', 'width': 100},
            {'name': 'actions', 'label': 'Actions', 'width': 120},
        ],
    })


def _audit_member_sensitive_read(member):
    if member.national_id or member.other_id_numbers:
        log_action(
            'ViewSensitiveData',
            'Member',
            member.pk,
            new_values={'fields': ['national_id', 'other_id_numbers']},
            branch_id=member.branch_id,
        )


@require_GET
def member_detail(request, pk):
    member = get_object_or_404(
        Member.objects.select_related('branch', 'center', 'group').prefetch_related(
            'nominees', 'kyc_documents', 'status_history'
        ),
        pk=pk,
    )
    _audit_member_sensitive_read(member)
    return render(request, 'members/detail.html', {
        'member': member,
        'statuses': Member.STATUS_CHOICES,
    })


def member_add(request):
    form = MemberForm(request.POST or None, request.FILES or None, request=request)
    if request.method == 'POST' and form.is_valid():
        member = form.save(commit=False)
        try:
            member = MemberService(request).create(member)
        except ValidationError as error:
            form.add_error(None, error)
        else:
            log_action(
                'Create',
                'Member',
                member.pk,
                new_values={
                    'member_code': member.member_code,
                    'status': member.status,
                    'branch_id': member.branch_id,
                },
                branch_id=member.branch_id,
            )
            message = 'Member registered successfully.'
            response = popup_json_response(
                request,
                message=message,
                data={'id': member.pk},
            )
            if response is not None:
                return response
            messages.success(request, message)
            return redirect('branch:Module_Members_detail', pk=member.pk)
    return render_popup_form(
        request,
        'members/form.html',
        {'form': form, 'title': 'Register member'},
        status=400 if request.method == 'POST' else 200,
    )


def member_edit(request, pk):
    member = get_object_or_404(Member.objects, pk=pk)
    _audit_member_sensitive_read(member)
    form = MemberForm(request.POST or None, request.FILES or None, instance=member, request=request)
    if request.method == 'POST' and form.is_valid():
        updated_form_member = form.save(commit=False)
        try:
            member = MemberService(request).update(updated_form_member, request.POST.get('version'))
        except Member.DoesNotExist:
            return JsonResponse({'success': False, 'message': 'Member not found.'}, status=404)
        except (ValidationError, TypeError, ValueError) as error:
            form.add_error(None, error)
        else:
            log_action(
                'Update',
                'Member',
                member.pk,
                new_values={
                    'member_code': member.member_code,
                    'status': member.status,
                    'branch_id': member.branch_id,
                },
                branch_id=member.branch_id,
            )
            message = 'Member profile updated.'
            response = popup_json_response(
                request,
                message=message,
                data={'id': member.pk},
            )
            if response is not None:
                return response
            messages.success(request, message)
            return redirect('branch:Module_Members_detail', pk=member.pk)
    return render_popup_form(
        request,
        'members/form.html',
        {
            'form': form,
            'title': f'Edit member {member.member_code}',
            'member': member,
            'version': member.version,
        },
        status=400 if request.method == 'POST' else 200,
    )


@require_POST
def member_status(request, pk):
    member = get_object_or_404(Member.objects, pk=pk)
    form = MemberStatusForm(request.POST)
    if not form.is_valid():
        return JsonResponse({'success': False, 'message': 'Provide a valid status and reason.'}, status=400)
    old_status = member.status
    try:
        member = MemberService(request).change_status(
            member,
            form.cleaned_data['status'],
            form.cleaned_data['reason'],
        )
    except ValidationError as error:
        return JsonResponse({'success': False, 'message': '; '.join(error.messages)}, status=400)
    log_action(
        'StatusChange',
        'Member',
        member.pk,
        old_values={'status': old_status},
        new_values={'status': member.status},
        remarks=form.cleaned_data['reason'],
        branch_id=member.branch_id,
    )
    messages.success(request, 'Member status updated.')
    return redirect('branch:Module_Members_detail', pk=member.pk)


def member_kyc(request, pk):
    member = get_object_or_404(Member.objects, pk=pk)
    form = MemberKYCForm(request.POST or None, request.FILES or None)
    if request.method == 'POST' and form.is_valid():
        document = form.save(commit=False)
        document.member = member
        document.full_clean()
        document.save()
        log_action(
            'Create',
            'MemberKYC',
            document.pk,
            new_values={'document_type': document.document_type, 'status': document.status},
            branch_id=member.branch_id,
        )
        response = popup_json_response(
            request,
            message='KYC document uploaded successfully.',
            data={'id': document.pk},
        )
        if response is not None:
            return response
        messages.success(request, 'KYC document uploaded for verification.')
        return redirect('branch:Module_Members_detail', pk=member.pk)
    return render_popup_form(
        request,
        'members/kyc_form.html',
        {'member': member, 'form': form},
        status=400 if request.method == 'POST' else 200,
    )


@require_POST
def member_kyc_verify(request, document_id):
    allowed_branch_ids = request.user.accessible_branch_ids(request.active_branch_id)
    document = get_object_or_404(
        MemberKYC.objects.select_related('member').filter(member__branch_id__in=allowed_branch_ids),
        pk=document_id,
    )
    status = request.POST.get('status')
    reason = request.POST.get('reason', '').strip()
    if status not in {MemberKYC.STATUS_VERIFIED, MemberKYC.STATUS_REJECTED}:
        return JsonResponse({'success': False, 'message': 'Select Verified or Rejected.'}, status=400)
    if status == MemberKYC.STATUS_REJECTED and not reason:
        return JsonResponse({'success': False, 'message': 'A rejection reason is required.'}, status=400)

    old_status = document.status
    document.status = status
    document.is_verified = status == MemberKYC.STATUS_VERIFIED
    document.verified_by = request.user
    document.verified_at = timezone.now()
    document.rejection_reason = reason if status == MemberKYC.STATUS_REJECTED else ''
    document.full_clean()
    document.save(update_fields=[
        'status', 'is_verified', 'verified_by', 'verified_at', 'rejection_reason',
    ])
    log_action(
        'Verify' if document.is_verified else 'Reject',
        'MemberKYC',
        document.pk,
        old_values={'status': old_status},
        new_values={'status': document.status},
        remarks=reason,
        branch_id=document.member.branch_id,
    )
    messages.success(request, f'KYC document {document.status}.')
    return redirect('branch:Module_Members_detail', pk=document.member_id)


@require_GET
def private_member_file(request, kind, file_id):
    allowed_branch_ids = request.user.accessible_branch_ids(request.active_branch_id)
    if kind == 'photo':
        member = get_object_or_404(
            Member.objects.filter(branch_id__in=allowed_branch_ids), pk=file_id
        )
        stored_file = member.photo
        content_type = 'image/jpeg'
        filename = f'{member.member_code}-photo.jpg'
        disposition = 'inline'
        entity_name = 'MemberPhoto'
        entity_id = member.pk
        branch_id = member.branch_id
    elif kind == 'kyc':
        document = get_object_or_404(
            MemberKYC.objects.select_related('member').filter(member__branch_id__in=allowed_branch_ids),
            pk=file_id,
        )
        stored_file = document.file
        content_type = document.mime_type if document.mime_type in {
            'image/jpeg', 'image/png', 'application/pdf',
        } else 'application/octet-stream'
        filename = document.file_name or 'kyc-document'
        disposition = 'attachment'
        entity_name = 'MemberKYC'
        entity_id = document.pk
        branch_id = document.member.branch_id
    else:
        return JsonResponse({'success': False, 'message': 'File not found.'}, status=404)

    if not stored_file:
        return JsonResponse({'success': False, 'message': 'File not found.'}, status=404)

    return private_media_response(
        stored_file,
        content_type=content_type,
        filename=filename,
        audit_entity=entity_name,
        audit_id=entity_id,
        branch_id=branch_id,
        disposition=disposition,
    )


ORGANIZATION_RESOURCES = {
    'centers': (Center, CenterForm, 'name', 'Center', 'Module_Center_list', 'Module_Center_add', 'Module_Center_edit'),
    'groups': (Group, GroupForm, 'name', 'Group', 'Module_Group_list', 'Module_Group_add', 'Module_Group_edit'),
    'staff': (Staff, StaffForm, 'full_name', 'Staff', 'Module_Staff_list', 'Module_Staff_add', 'Module_Staff_edit'),
}


def _grid_page_size(request):
    try:
        return min(max(int(request.GET.get('rows', 20)), 1), 200)
    except (TypeError, ValueError):
        return 20


@require_GET
def organization_list(request, resource):
    model, _, order_field, singular, _, add_route, edit_route = ORGANIZATION_RESOURCES[resource]
    allowed_branch_ids = request.user.accessible_branch_ids(request.active_branch_id)
    branch_options = list(
        Branch.objects.filter(pk__in=allowed_branch_ids)
        .order_by('name')
        .values_list('pk', 'name')
    )
    queryset = model.objects.filter(is_active=True).select_related('branch')
    if resource == 'groups':
        queryset = queryset.select_related('center')

    name = request.GET.get('name', '').strip()
    code = request.GET.get('code', '').strip()
    phone = request.GET.get('phone', '').strip()
    branch = request.GET.get('branch', '').strip()
    if name:
        queryset = queryset.filter(**{f'{order_field}__icontains': name})
    if resource != 'staff' and code:
        queryset = queryset.filter(code__icontains=code)
    if resource == 'staff' and phone:
        queryset = queryset.filter(phone__icontains=phone)
    if branch:
        try:
            branch_id = int(branch)
        except ValueError:
            queryset = queryset.none()
        else:
            if branch_id in allowed_branch_ids:
                queryset = queryset.filter(branch_id=branch_id)
            else:
                queryset = queryset.none()

    sort_fields = {
        order_field: order_field,
        'branch': 'branch__name',
    }
    if resource == 'centers':
        sort_fields.update({
            'code': 'code',
            'meeting_day': 'meeting_day',
            'meeting_time': 'meeting_time',
        })
    elif resource == 'groups':
        sort_fields.update({'code': 'code', 'center': 'center__name'})
    else:
        sort_fields.update({'phone': 'phone', 'designation': 'designation'})
    sort_name = request.GET.get('sidx', '')
    sort_field = sort_fields.get(sort_name, order_field)
    if request.GET.get('sord') == 'desc':
        sort_field = f'-{sort_field}'
    queryset = queryset.order_by(sort_field, 'pk')
    paginator = Paginator(queryset, _grid_page_size(request))
    page_obj = paginator.get_page(request.GET.get('page', 1))

    if request.GET.get('ajax'):
        rows = []
        for record in page_obj.object_list:
            row = {
                'id': record.pk,
                order_field: getattr(record, order_field),
                'branch': record.branch.name,
            }
            if resource == 'centers':
                row.update({
                    'code': record.code or '',
                    'meeting_day': record.meeting_day or '',
                    'meeting_time': record.meeting_time or '',
                })
            elif resource == 'groups':
                row['code'] = record.code or ''
                row['center'] = record.center.name if record.center_id else ''
            else:
                row['phone'] = record.phone or ''
                row['designation'] = record.designation or ''
            row['actions'] = (
                format_html(
                    '<a href="{}?popup=1" data-popup data-popup-title="Edit {}">Edit</a>',
                    reverse(f'branch:{edit_route}', args=[record.pk]),
                    singular.lower(),
                )
                if user_has_route_permission(request.user, edit_route)
                else ''
            )
            rows.append(row)
        return JsonResponse({
            'rows': rows,
            'page': page_obj.number,
            'total': paginator.num_pages,
            'records': paginator.count,
        })

    columns = [{'name': order_field, 'label': 'Name', 'width': 220, 'priority': 1}]
    if resource == 'staff':
        columns.append({'name': 'phone', 'label': 'Phone', 'width': 130, 'priority': 2})
    else:
        columns.append({'name': 'code', 'label': 'Code', 'width': 110, 'priority': 2})
    columns.append({'name': 'branch', 'label': 'Branch', 'width': 160, 'priority': 2})
    if resource == 'centers':
        columns.extend([
            {'name': 'meeting_day', 'label': 'Meeting day', 'width': 120, 'priority': 3},
            {'name': 'meeting_time', 'label': 'Meeting time', 'width': 120, 'priority': 3},
        ])
    elif resource == 'groups':
        columns.append({'name': 'center', 'label': 'Center', 'width': 180, 'priority': 3})
    else:
        columns.append({'name': 'designation', 'label': 'Designation', 'width': 160, 'priority': 3})
    columns.append({'name': 'actions', 'label': 'Actions', 'width': 90, 'priority': 1, 'sortable': False})
    identity_filter = (
        {
            'name': 'phone',
            'label': 'Phone',
            'value': phone,
            'placeholder': 'Phone',
        }
        if resource == 'staff'
        else {
            'name': 'code',
            'label': 'Code',
            'value': code,
            'placeholder': f'{singular} code',
        }
    )

    return render(request, 'branch/organization_list.html', {
        'resource': resource,
        'title': singular if resource == 'staff' else f'{singular}s',
        'singular': singular,
        'list_title': singular if resource == 'staff' else f'{singular}s',
        'grid_url': request.path,
        'initial_page_text': f'Page {page_obj.number} of {paginator.num_pages}',
        'default_sort_name': order_field,
        'default_sort_order': 'asc',
        'add_url': (
            reverse(f'branch:{add_route}')
            if user_has_route_permission(request.user, add_route)
            else ''
        ),
        'add_title': f'Create {singular.lower()}',
        'list_columns': columns,
        'list_filters': [
            {
                'name': 'name',
                'label': 'Name',
                'value': name,
                'placeholder': f'{singular} name',
            },
            identity_filter,
            {
                'name': 'branch',
                'label': 'Branch',
                'type': 'select',
                'value': branch,
                'options': [(str(pk), branch_name) for pk, branch_name in branch_options],
            },
        ],
    })


@transaction.atomic
def organization_form(request, resource, pk=None):
    model, form_class, _, singular, list_route, _, _ = ORGANIZATION_RESOURCES[resource]
    instance = get_object_or_404(model.objects, pk=pk, is_active=True) if pk else None
    form = form_class(request.POST or None, instance=instance, request=request)
    if request.method == 'POST' and form.is_valid():
        record = form.save(commit=False)
        try:
            record.full_clean()
            record.save()
            form.save_m2m()
        except ValidationError as error:
            form.add_error(None, error)
        else:
            log_action(
                'Update' if instance else 'Create',
                model.__name__,
                record.pk,
                new_values={'name': getattr(record, 'name', getattr(record, 'full_name', ''))},
                branch_id=record.branch_id,
            )
            message = f'{singular} saved successfully.'
            response = popup_json_response(
                request,
                message=message,
                data={'id': record.pk},
            )
            if response is not None:
                return response
            messages.success(request, message)
            return redirect(f'branch:{list_route}')
    return render_popup_form(request, 'branch/organization_form.html', {
        'resource': resource,
        'title': f'Edit {singular}' if instance else f'Create {singular}',
        'list_url': reverse(f'branch:{list_route}'),
        'form': form,
        'pk': pk,
    }, status=400 if request.method == 'POST' else 200)


@require_GET
def day_end_checklist(request):
    raw_branch_id = request.GET.get("branch") or request.active_branch_id or request.user.branch_id
    try:
        branch_id = int(raw_branch_id)
        summary = BranchDayService(request).checklist(branch_id=branch_id)
    except (TypeError, ValueError):
        return JsonResponse({"success": False, "message": "Select a valid branch."}, status=400)
    except Branch.DoesNotExist:
        from django.http import Http404

        raise Http404
    except PermissionDenied as error:
        return JsonResponse({"success": False, "message": str(error)}, status=403)
    form = DayEndCloseForm(
        request=request,
        initial={"branch": summary["branch"], "cash_count": summary["cash_book"]},
    )
    reopen_form = DayEndReopenForm(
        request=request, initial={"branch": summary["branch"]}
    )
    return render(
        request,
        "branch/day_end_checklist.html",
        {"summary": summary, "form": form, "reopen_form": reopen_form},
    )


@require_POST
def day_end_close(request):
    form = DayEndCloseForm(request.POST, request=request)
    if not form.is_valid():
        return JsonResponse(
            {"success": False, "message": "Correct the day-end details.", "errors": form.errors},
            status=400,
        )
    try:
        BranchDayService(request).close(
            branch_id=form.cleaned_data["branch"].pk,
            cash_count=form.cleaned_data["cash_count"],
            cash_difference_reason=form.cleaned_data["cash_difference_reason"],
            carryover_note=form.cleaned_data["carryover_note"],
        )
    except (ValidationError, PermissionDenied) as error:
        if isinstance(error, ValidationError):
            return JsonResponse(
                {"success": False, "message": "; ".join(error.messages)}, status=400
            )
        return JsonResponse({"success": False, "message": str(error)}, status=403)
    messages.success(request, "Business day closed.")
    return redirect("branch:Module_Branch_day_end_checklist")


@require_POST
def day_end_reopen(request):
    form = DayEndReopenForm(request.POST, request=request)
    if not form.is_valid():
        return JsonResponse(
            {"success": False, "message": "Correct the reopening details.", "errors": form.errors},
            status=400,
        )
    try:
        BranchDayService(request).reopen(
            branch_id=form.cleaned_data["branch"].pk,
            business_date=form.cleaned_data["business_date"],
            reason=form.cleaned_data["reason"],
        )
    except (ValidationError, PermissionDenied) as error:
        if isinstance(error, ValidationError):
            return JsonResponse(
                {"success": False, "message": "; ".join(error.messages)}, status=400
            )
        return JsonResponse({"success": False, "message": str(error)}, status=403)
    messages.success(request, "Business day reopened.")
    return redirect("branch:Module_Branch_day_end_checklist")


@require_GET
def holiday_list(request):
    allowed = request.user.accessible_branch_ids(request.active_branch_id)
    branch_options = list(
        Branch.objects.filter(pk__in=allowed)
        .order_by('name')
        .values_list('pk', 'name')
    )
    holidays = BranchHoliday.objects.filter(branch_id__in=allowed).select_related('branch')
    name = request.GET.get('name', '').strip()
    date = request.GET.get('date', '').strip()
    branch = request.GET.get('branch', '').strip()
    status = request.GET.get('status', '').strip()
    if name:
        holidays = holidays.filter(name__icontains=name)
    if date:
        parsed_date = parse_date(date)
        holidays = holidays.filter(date=parsed_date) if parsed_date else holidays.none()
    if status in {'active', 'inactive'}:
        holidays = holidays.filter(is_active=(status == 'active'))
    if branch:
        try:
            branch_id = int(branch)
        except ValueError:
            holidays = holidays.none()
        else:
            if branch_id in allowed:
                holidays = holidays.filter(branch_id=branch_id)
            else:
                holidays = holidays.none()

    sort_fields = {
        'branch': 'branch__name',
        'date': 'date',
        'name': 'name',
        'status': 'is_active',
    }
    sort_field = sort_fields.get(request.GET.get('sidx'), 'date')
    if request.GET.get('sord') == 'desc':
        sort_field = f'-{sort_field}'
    holidays = holidays.order_by(sort_field, 'pk')
    paginator = Paginator(holidays, _grid_page_size(request))
    page_obj = paginator.get_page(request.GET.get('page', 1))
    if request.GET.get('ajax'):
        rows = []
        for holiday in page_obj.object_list:
            row = {
                'id': holiday.pk,
                'branch': holiday.branch.name,
                'date': holiday.date.isoformat(),
                'name': holiday.name,
                'status': 'Active' if holiday.is_active else 'Inactive',
                'actions': (
                    format_html(
                        '<a href="{}?popup=1" data-popup data-popup-title="Edit holiday">Edit</a>',
                        reverse('branch:Module_BranchHoliday_edit', args=[holiday.pk]),
                    )
                    if user_has_route_permission(request.user, 'Module_BranchHoliday_edit')
                    else ''
                ),
            }
            rows.append(row)
        return JsonResponse({
            'rows': rows,
            'page': page_obj.number,
            'total': paginator.num_pages,
            'records': paginator.count,
        })

    return render(request, 'branch/holiday_list.html', {
        'list_title': 'Branch holidays',
        'grid_url': request.path,
        'initial_page_text': f'Page {page_obj.number} of {paginator.num_pages}',
        'default_sort_name': 'date',
        'default_sort_order': 'asc',
        'add_url': (
            reverse('branch:Module_BranchHoliday_create')
            if user_has_route_permission(request.user, 'Module_BranchHoliday_create')
            else ''
        ),
        'add_title': 'Add holiday',
        'list_columns': [
            {'name': 'name', 'label': 'Name', 'width': 220, 'priority': 1},
            {'name': 'date', 'label': 'Date', 'width': 130, 'priority': 2},
            {'name': 'branch', 'label': 'Branch', 'width': 180, 'priority': 2},
            {'name': 'status', 'label': 'Status', 'width': 100, 'priority': 2},
            {'name': 'actions', 'label': 'Actions', 'width': 90, 'priority': 1, 'sortable': False},
        ],
        'list_filters': [
            {'name': 'name', 'label': 'Holiday name', 'value': name, 'placeholder': 'Holiday name'},
            {'name': 'date', 'label': 'Date', 'type': 'date', 'value': date},
            {
                'name': 'branch',
                'label': 'Branch',
                'type': 'select',
                'value': branch,
                'options': [(str(pk), branch_name) for pk, branch_name in branch_options],
            },
            {
                'name': 'status',
                'label': 'Status',
                'type': 'select',
                'value': status,
                'options': [('active', 'Active'), ('inactive', 'Inactive')],
            },
        ],
    })


def holiday_form(request, pk=None):
    allowed = request.user.accessible_branch_ids(request.active_branch_id)
    holiday = None
    if pk is not None:
        holiday = get_object_or_404(
            BranchHoliday.objects.filter(branch_id__in=allowed), pk=pk
        )
    form = BranchHolidayForm(request.POST or None, request=request, instance=holiday)
    if request.method == "POST" and form.is_valid():
        old_values = (
            {
                "branch_id": holiday.branch_id,
                "date": holiday.date.isoformat(),
                "name": holiday.name,
                "is_active": holiday.is_active,
            }
            if holiday
            else {}
        )
        instance = form.save(commit=False)
        instance.branch_id = form.cleaned_data["branch"].pk
        try:
            instance.full_clean()
            instance.save()
        except ValidationError as error:
            form.add_error(None, error)
        else:
            log_action(
                "Update" if holiday else "Create",
                "BranchHoliday",
                instance.pk,
                old_values=old_values,
                new_values={
                    "branch_id": instance.branch_id,
                    "date": instance.date.isoformat(),
                    "name": instance.name,
                    "is_active": instance.is_active,
                },
                branch_id=instance.branch_id,
            )
            response = popup_json_response(
                request, message="Holiday saved.", data={"id": instance.pk}
            )
            if response is not None:
                return response
            messages.success(request, "Holiday saved.")
            return redirect("branch:Module_BranchHoliday_list")
    return render_popup_form(
        request,
        "branch/holiday_form.html",
        {"form": form, "title": "Edit holiday" if holiday else "Add holiday"},
        status=400 if request.method == "POST" else 200,
    )
