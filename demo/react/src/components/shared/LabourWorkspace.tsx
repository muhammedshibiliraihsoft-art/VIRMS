import React, { useEffect, useMemo, useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { CalendarCheck2, CheckCircle2, Clock3, IndianRupee, ScanFace, Search, UserPlus, Users, Wallet } from 'lucide-react';
import { accountingAccounts } from '../../api/accountingApi';
import { authApi } from '../../api/authApi';
import {
  garageApi,
  LabourAttendanceStatus,
  LabourAbsencePreview,
  LabourPerson,
  LabourWageType,
} from '../../api/garageApi';
import { queryKeys } from '../../api/queryKeys';
import { hasCompanyBranchReadRole, useCompanyModuleStates } from '../../api/queries';
import { useAuth } from '../../auth/AuthContext';
import { LabourPaymentCorrection } from './LabourPaymentCorrection';
import { istDateString, istDateTimeLocal, istLocalToIso, shiftIstDate } from '../../utils/istDate';
import { OvertimeModal } from './OvertimeModal';
import { AbsenceReviewDialog } from './AbsenceReviewDialog';
import { SalaryCreditList } from './SalaryCreditList';
import { LabourRecentTab } from './LabourRecentTab';

function currentLocalTime(): string {
  return istDateTimeLocal();
}

function currentLocalDate(): string {
  return istDateString();
}

function currentLocalMonth(): string {
  return currentLocalDate().slice(0, 7);
}

function fmtInr(raw: string | undefined): string {
  const val = Number(raw ?? '0');
  if (!Number.isFinite(val)) return '₹0.00';
  const sign = val < 0 ? '-' : '';
  return `${sign}₹${Math.abs(val).toLocaleString('en-IN', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
}

type OpeningBalanceType = 'payable' | 'receivable';

function signedOpeningBalance(type: OpeningBalanceType, amountStr: string): string {
  const trimmed = amountStr.trim();
  if (!trimmed) return '0.00';
  const num = Number(trimmed);
  if (!Number.isFinite(num) || num <= 0) return '0.00';
  return type === 'receivable' ? (-num).toFixed(2) : num.toFixed(2);
}

function splitOpeningBalance(value?: string): { type: OpeningBalanceType; amount: string } {
  const num = Number(value ?? '0');
  if (!Number.isFinite(num) || num === 0) return { type: 'payable', amount: '' };
  if (num < 0) return { type: 'receivable', amount: Math.abs(num).toFixed(2) };
  return { type: 'payable', amount: num.toFixed(2) };
}

function wageLabel(person: LabourPerson): string {
  if (person.wage_type === 'DAILY') return `${fmtInr(person.wage_rate)} / day`;
  if (person.wage_type === 'HOURLY') return `${fmtInr(person.wage_rate)} / hr`;
  return 'Manual only';
}

interface DraftMark {
  status: LabourAttendanceStatus;
  worked_hours: string;
  note: string;
  expected_revision_version?: number | null;
}

type AttendanceSubmission = Parameters<typeof garageApi.bulkMarkAttendance>[2];

export const LabourWorkspace: React.FC = () => {
  const { user, status, currentCompany } = useAuth();
  const client = useQueryClient();
  const modules = useCompanyModuleStates();
  const companyId = currentCompany?.id ?? '';
  const userId = user?.id ?? '';
  const allowed = status === 'authenticated' && !!companyId && hasCompanyBranchReadRole(user);
  const labourOn = modules.isSuccess && modules.data.modules.some(row => row.code === 'labour' && row.state === 'enabled');
  const accountingOn = modules.isSuccess && modules.data.modules.some(row => row.code === 'accounting' && row.state === 'enabled');
  const canWrite = !!currentCompany?.roles.includes('accountant') && labourOn;

  const [activeTab, setActiveTab] = useState<'workers' | 'attendance' | 'recent_attendance' | 'recent_work'>('workers');
  const [detailTab, setDetailTab] = useState<'overview' | 'attendance' | 'payments'>('overview');
  const [page, setPage] = useState(1);
  const [branchPage, setBranchPage] = useState(1);
  const [paymentPage, setPaymentPage] = useState(1);
  const [attPage, setAttPage] = useState(1);
  const [filterBranchId, setFilterBranchId] = useState('');
  const [searchText, setSearchText] = useState('');
  const [selectedMonth, setSelectedMonth] = useState(currentLocalMonth);
  const [attendanceDate, setAttendanceDate] = useState(currentLocalDate);
  const [draftMarks, setDraftMarks] = useState<Record<string, DraftMark>>({});
  const [attendanceSavedMsg, setAttendanceSavedMsg] = useState<string | null>(null);
  const [absenceReview, setAbsenceReview] = useState<{ preview: LabourAbsencePreview; submission: AttendanceSubmission } | null>(null);

  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [selectedFallback, setSelectedFallback] = useState<LabourPerson | null>(null);
  const [overtimePerson, setOvertimePerson] = useState<LabourPerson | null>(null);
  const [deleteTarget, setDeleteTarget] = useState<LabourPerson | null>(null);
  const [deleteMessage, setDeleteMessage] = useState<string | null>(null);
  const [creating, setCreating] = useState(false);
  const [paying, setPaying] = useState(false);
  const [editing, setEditing] = useState(false);
  const [correctionBusy, setCorrectionBusy] = useState(false);

  // Edit form fields
  const [editName, setEditName] = useState('');
  const [editPhone, setEditPhone] = useState('');
  const [editRoleLabel, setEditRoleLabel] = useState('');
  const [editWageType, setEditWageType] = useState<LabourWageType>('NONE');
  const [editWageRate, setEditWageRate] = useState('');
  const [editWageNote, setEditWageNote] = useState('');
  const [editObType, setEditObType] = useState<OpeningBalanceType>('payable');
  const [editObAmount, setEditObAmount] = useState('');
  const [editObNote, setEditObNote] = useState('');
  const [editFaceEnrolled, setEditFaceEnrolled] = useState(false);
  const [editFaceRef, setEditFaceRef] = useState('');
  const [editVersion, setEditVersion] = useState('');

  // Create form fields
  const [name, setName] = useState('');
  const [phone, setPhone] = useState('');
  const [branchId, setBranchId] = useState('');
  const [roleLabel, setRoleLabel] = useState('');
  const [wageType, setWageType] = useState<LabourWageType>('NONE');
  const [wageRate, setWageRate] = useState('');
  const [obType, setObType] = useState<OpeningBalanceType>('payable');
  const [obAmount, setObAmount] = useState('');
  const [obNote, setObNote] = useState('');
  const [faceEnrolled, setFaceEnrolled] = useState(false);
  const [faceSubjectRef, setFaceSubjectRef] = useState('');

  // Payment form fields
  const [amount, setAmount] = useState('');
  const [accountId, setAccountId] = useState('');
  const [note, setNote] = useState('');
  const [effectiveAt, setEffectiveAt] = useState(currentLocalTime);

  const supportsAttendance = typeof garageApi.dailyAttendance === 'function';
  const supportsSummary = typeof garageApi.salarySummary === 'function';
  const supportsPersonAtt = typeof garageApi.personAttendance === 'function';

  const branches = useQuery({
    queryKey: queryKeys.branches(userId, companyId, branchPage),
    queryFn: ({ signal }) => authApi.branches(companyId, branchPage, signal),
    enabled: allowed,
    retry: false,
  });

  const hasFilters = Boolean(filterBranchId || searchText.trim());
  const people = useQuery({
    queryKey: ['labour', userId, companyId, 'people', page, filterBranchId, searchText.trim()],
    queryFn: ({ signal }) =>
      hasFilters
        ? garageApi.people(companyId, page, signal, {
            branchId: filterBranchId || undefined,
            search: searchText.trim() || undefined,
          })
        : garageApi.people(companyId, page, signal),
    enabled: allowed,
    retry: false,
  });

  const salarySummary = useQuery({
    queryKey: ['labour', userId, companyId, 'salary-summary', selectedMonth, filterBranchId],
    queryFn: ({ signal }) =>
      garageApi.salarySummary(
        companyId,
        { month: selectedMonth, branchId: filterBranchId || undefined },
        signal,
      ),
    enabled: allowed && supportsSummary,
    retry: false,
  });

  const dailyAttendance = useQuery({
    queryKey: ['labour', userId, companyId, 'daily-attendance', attendanceDate, filterBranchId],
    queryFn: ({ signal }) =>
      garageApi.dailyAttendance(
        companyId,
        { date: attendanceDate, branchId: filterBranchId || undefined, isActive: true },
        signal,
      ),
    enabled: allowed && supportsAttendance && activeTab === 'attendance',
    retry: false,
  });

  const summaryWorkersById = useMemo(() => {
    const map = new Map<string, LabourPerson>();
    for (const w of salarySummary.data?.workers ?? []) map.set(w.id, w);
    return map;
  }, [salarySummary.data]);

  const enrichedPeople = useMemo(() => {
    const rows = people.data?.results ?? [];
    return rows.map(row => summaryWorkersById.get(row.id) ?? row);
  }, [people.data, summaryWorkersById]);

  const livePerson = selectedId ? enrichedPeople.find(person => person.id === selectedId) ?? summaryWorkersById.get(selectedId) ?? null : null;
  const selected = useMemo(() => {
    if (!selectedId) return null;
    if (!livePerson) return selectedFallback?.id === selectedId ? selectedFallback : null;
    if (!selectedFallback || selectedFallback.id !== selectedId) return livePerson;
    if (livePerson.status_version !== selectedFallback.status_version) {
      return livePerson.status_version > selectedFallback.status_version ? livePerson : selectedFallback;
    }
    return livePerson.updated_at >= selectedFallback.updated_at ? livePerson : selectedFallback;
  }, [selectedId, livePerson, selectedFallback]);
  const editChanged = editing && selected !== null && selected.updated_at !== editVersion;

  const payments = useQuery({
    queryKey: ['labour', userId, companyId, 'payments', selected?.id, paymentPage],
    queryFn: ({ signal }) => garageApi.payments(companyId, selected!.id, paymentPage, signal),
    enabled: allowed && !!selected,
    retry: false,
  });

  const personAtt = useQuery({
    queryKey: ['labour', userId, companyId, 'person-attendance', selected?.id, selectedMonth, attPage],
    queryFn: ({ signal }) => garageApi.personAttendance(companyId, selected!.id, { page: attPage, month: selectedMonth }, signal),
    enabled: allowed && !!selected && supportsPersonAtt,
    retry: false,
  });

  const accounts = useQuery({
    queryKey: queryKeys.accountingAccounts(userId, companyId),
    queryFn: ({ signal }) => accountingAccounts(companyId, signal),
    enabled: allowed && paying && accountingOn,
    retry: false,
  });

  const invalidateLabourAll = () =>
    Promise.all([
      client.invalidateQueries({ queryKey: ['labour', userId, companyId] }),
      client.invalidateQueries({ queryKey: ['labour-recent', userId, companyId] }),
    ]);

  const [nameError, setNameError] = useState<string | null>(null);
  const [editNameError, setEditNameError] = useState<string | null>(null);

  const create = useMutation({
    mutationFn: () => {
      const payload: Record<string, unknown> = {
        branch_id: branchId,
        name: name.trim(),
        phone: phone.trim(),
      };
      if (roleLabel.trim()) payload.role_label = roleLabel.trim();
      if (wageType !== 'NONE' && wageRate.trim()) {
        payload.wage_type = wageType;
        payload.wage_rate = Number(wageRate).toFixed(2);
      } else if (wageType === 'NONE') {
        payload.wage_type = 'NONE';
      }
      if (faceEnrolled) payload.face_enrolled = true;
      if (faceSubjectRef.trim()) payload.face_subject_ref = faceSubjectRef.trim();
      const signedOb = signedOpeningBalance(obType, obAmount);
      if (signedOb !== '0.00') payload.opening_balance = signedOb;
      if (obNote.trim()) payload.opening_balance_note = obNote.trim();
      return garageApi.createPerson(companyId, userId, payload);
    },
    onSuccess: async person => {
      await invalidateLabourAll();
      setSelectedId(person.id);
      setSelectedFallback(person);
      setCreating(false);
      setName('');
      setPhone('');
      setBranchId('');
      setRoleLabel('');
      setWageType('NONE');
      setWageRate('');
      setObType('payable');
      setObAmount('');
      setObNote('');
      setFaceEnrolled(false);
      setFaceSubjectRef('');
      setNameError(null);
    },
  });

  const update = useMutation({
    mutationFn: (person: LabourPerson) => {
      const cleanRole = editRoleLabel.trim();
      const origRole = person.role_label ?? '';
      const origWt = person.wage_type ?? 'NONE';
      const origWr = person.wage_rate ?? '0.00';
      const nextRateStr = editWageType === 'NONE' ? '0.00' : (editWageRate.trim() ? Number(editWageRate).toFixed(2) : origWr);
      const origFace = Boolean(person.face_enrolled);
      const origFaceRef = person.face_subject_ref ?? '';

      const wageModified = editWageType !== origWt || nextRateStr !== origWr;
      const roleModified = cleanRole !== origRole;
      const faceModified = editFaceEnrolled !== origFace || editFaceRef.trim() !== origFaceRef;
      const nextObStr = signedOpeningBalance(editObType, editObAmount);
      const origObStr = Number(person.opening_balance ?? '0').toFixed(2);
      const obModified = nextObStr !== origObStr;
      const origObNote = person.opening_balance_note ?? '';
      const obNoteModified = editObNote.trim() !== origObNote;

      const body: Parameters<typeof garageApi.updatePerson>[3] = {
        name: editName.trim(),
        phone: editPhone.trim(),
        expected_updated_at: editVersion,
      };
      if (roleModified) body.role_label = cleanRole;
      if (wageModified) {
        body.wage_type = editWageType;
        body.wage_rate = nextRateStr;
        if (editWageNote.trim()) body.wage_note = editWageNote.trim();
      }
      if (obModified) body.opening_balance = nextObStr;
      if (obNoteModified) body.opening_balance_note = editObNote.trim();
      if (faceModified) {
        body.face_enrolled = editFaceEnrolled;
        body.face_subject_ref = editFaceRef.trim();
      }
      return garageApi.updatePerson(companyId, userId, person.id, body);
    },
    onSuccess: async person => {
      await invalidateLabourAll();
      setSelectedId(person.id);
      setSelectedFallback(person);
      setEditing(false);
      setEditNameError(null);
    },
    onError: () => {
      void invalidateLabourAll();
    },
  });

  const changeStatus = useMutation({
    mutationFn: (person: LabourPerson) => garageApi.setPersonStatus(companyId, userId, person.id, !person.is_active, person.status_version),
    onSuccess: async person => {
      await invalidateLabourAll();
      setSelectedId(person.id);
      setSelectedFallback(person);
      if (!person.is_active) setPaying(false);
    },
    onError: () => {
      void invalidateLabourAll();
    },
  });

  const deletePerson = useMutation({
    mutationFn: (person: LabourPerson) =>
      garageApi.deletePerson(companyId, userId, person.id, person.status_version),
    onSuccess: async result => {
      setDeleteTarget(null);
      setDeleteMessage(result.message || (result.mode === 'deleted' ? 'Worker permanently deleted.' : 'Worker deactivated.'));
      await invalidateLabourAll();
      if (result.mode === 'deleted') {
        if (selectedId === result.person_id) setSelectedId(null);
        setSelectedFallback(null);
        setPaying(false);
        setEditing(false);
      } else if (result.person) {
        setSelectedId(result.person.id);
        setSelectedFallback(result.person);
        setPaying(false);
      }
    },
    onError: () => {
      void invalidateLabourAll();
    },
  });

  const payment = useMutation({
    mutationFn: (person: LabourPerson) =>
      garageApi.payPerson(companyId, userId, person.id, {
        account_id: accountId,
        amount,
        effective_at: istLocalToIso(effectiveAt),
        note: note.trim(),
      }),
    onSuccess: async (_result, person) => {
      await Promise.all([
        invalidateLabourAll(),
        client.invalidateQueries({ queryKey: ['labour', userId, companyId, 'payments', person.id] }),
        client.invalidateQueries({ queryKey: queryKeys.accountingBase(userId, companyId) }),
      ]);
      setPaying(false);
      setAmount('');
      setAccountId('');
      setNote('');
    },
  });

  const saveBulkAttendance = useMutation({
    mutationFn: (submission: AttendanceSubmission) => garageApi.bulkMarkAttendance(companyId, userId, submission),
    onSuccess: async res => {
      setDraftMarks({});
      setAbsenceReview(null);
      setAttendanceSavedMsg(`Saved attendance for ${res.marked_count} worker${res.marked_count === 1 ? '' : 's'} on ${res.attendance_date}.`);
      await Promise.all([
        invalidateLabourAll(),
        client.invalidateQueries({ queryKey: ['vehicle-work', userId, companyId] }),
        client.invalidateQueries({ queryKey: ['overtime', userId, companyId] }),
      ]);
    },
  });

  const reviewAbsence = useMutation({
    mutationFn: async (submission: AttendanceSubmission) => {
      const absentIds = submission.entries.filter(entry => entry.status === 'ABSENT').map(entry => entry.person_id);
      const salaryEntries = submission.entries.filter(entry => entry.status !== 'ABSENT' && (entry.expected_revision_version ?? 0) > 0);
      const reviews = await Promise.all([
        ...(absentIds.length ? [garageApi.previewAbsence(companyId, submission.attendance_date, absentIds)] : []),
        ...(salaryEntries.length ? [garageApi.previewAttendanceSalary(companyId, {
          attendance_date: submission.attendance_date, branch_id: submission.branch_id, entries: salaryEntries,
        })] : []),
      ]);
      return { attendance_date: submission.attendance_date, results: reviews.flatMap(review => review.results) };
    },
    onSuccess: (preview, submission) => {
      if (preview.results.some(row => row.requires_review || row.vehicles.length > 0 || row.overtime.length > 0)) {
        setAbsenceReview({ preview, submission });
      } else {
        saveBulkAttendance.mutate(submission);
      }
    },
  });

  const beginAttendanceSave = () => {
    setAttendanceSavedMsg(null);
    saveBulkAttendance.reset();
    reviewAbsence.reset();
    const submission: AttendanceSubmission = {
      attendance_date: attendanceDate,
      branch_id: filterBranchId || null,
      source: 'MANUAL',
      entries: Object.entries(draftMarks).map(([personId, mark]) => ({
        person_id: personId,
        status: mark.status,
        worked_hours: mark.status === 'ABSENT' ? '0.00' : (mark.worked_hours ? Number(mark.worked_hours).toFixed(2) : undefined),
        note: mark.note.trim(),
        expected_revision_version: mark.expected_revision_version ?? 0,
      })),
    };
    if (submission.entries.some(entry => entry.status === 'ABSENT' || (entry.expected_revision_version ?? 0) > 0)) reviewAbsence.mutate(submission);
    else saveBulkAttendance.mutate(submission);
  };

  const busy = correctionBusy || create.isPending || update.isPending || changeStatus.isPending || deletePerson.isPending || payment.isPending || saveBulkAttendance.isPending || reviewAbsence.isPending || Boolean(absenceReview);

  useEffect(() => {
    setSelectedId(null);
    setSelectedFallback(null);
    setCreating(false);
    setPaying(false);
    setEditing(false);
    setPage(1);
    setPaymentPage(1);
    setAttPage(1);
    setBranchPage(1);
    setNameError(null);
    setEditNameError(null);
    setDraftMarks({});
    setAttendanceSavedMsg(null);
  }, [companyId, userId]);

  useEffect(() => {
    setDraftMarks({});
    setAttendanceSavedMsg(null);
  }, [attendanceDate, filterBranchId]);

  const inputClass = 'w-full rounded-lg border border-gray-300 bg-white px-3 py-2 text-xs dark:border-zinc-700 dark:bg-zinc-900 dark:text-white';

  const openPaymentFor = (person: LabourPerson) => {
    payment.reset();
    setEffectiveAt(currentLocalTime());
    const dueNum = Number(person.balance_due ?? '0');
    setAmount(dueNum > 0 ? dueNum.toFixed(2) : '');
    setNote(dueNum > 0 ? `Salary settlement (${selectedMonth})` : '');
    setEditing(false);
    setPaying(true);
  };

  const openEditFor = (person: LabourPerson) => {
    setEditName(person.name);
    setEditPhone(person.phone);
    setEditRoleLabel(person.role_label ?? '');
    setEditWageType(person.wage_type ?? 'NONE');
    setEditWageRate(person.wage_rate && Number(person.wage_rate) > 0 ? person.wage_rate : '');
    setEditWageNote('');
    const parsedOb = splitOpeningBalance(person.opening_balance);
    setEditObType(parsedOb.type);
    setEditObAmount(parsedOb.amount);
    setEditObNote(person.opening_balance_note ?? '');
    setEditFaceEnrolled(Boolean(person.face_enrolled));
    setEditFaceRef(person.face_subject_ref ?? '');
    setEditVersion(person.updated_at);
    setEditNameError(null);
    setEditing(true);
    setPaying(false);
    update.reset();
  };

  if (!allowed) return <p className="text-sm text-gray-500">A permitted Company account is required.</p>;

  return (
    <div className="space-y-3">
      {/* Header Bar */}
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <h2 className="text-sm font-extrabold tracking-tight text-gray-950 dark:text-white">Labour &amp; Attendance</h2>
          <p className="text-[11px] text-gray-500 dark:text-gray-400">
            Daily/Hourly wages, manual roll-call (Face-attendance ready), and salary settlement
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          {supportsAttendance && (
            <div className="inline-flex rounded-full border border-[#e5ddd4] bg-[#faf7f4] p-0.5 text-xs dark:border-zinc-700 dark:bg-zinc-900">
              <button
                type="button"
                disabled={busy}
                onClick={() => setActiveTab('workers')}
                className={`inline-flex items-center gap-1 rounded-full px-3 py-1.5 text-xs font-bold transition cursor-pointer ${
                  activeTab === 'workers'
                    ? 'bg-[#18181b] text-white dark:bg-white dark:text-black'
                    : 'text-gray-600 hover:text-gray-950 dark:text-gray-300'
                }`}
              >
                <Users className="h-3.5 w-3.5" />
                <span>Workers &amp; Salary</span>
              </button>
              <button
                type="button"
                disabled={busy}
                onClick={() => setActiveTab('attendance')}
                className={`inline-flex items-center gap-1 rounded-full px-3 py-1.5 text-xs font-bold transition cursor-pointer ${
                  activeTab === 'attendance'
                    ? 'bg-[#18181b] text-white dark:bg-white dark:text-black'
                    : 'text-gray-600 hover:text-gray-950 dark:text-gray-300'
                }`}
              >
                <CalendarCheck2 className="h-3.5 w-3.5" />
                <span>Daily Attendance</span>
              </button>
              <button
                type="button"
                disabled={busy}
                onClick={() => setActiveTab('recent_attendance')}
                className={`inline-flex items-center gap-1 rounded-full px-3 py-1.5 text-xs font-bold transition cursor-pointer ${
                  activeTab === 'recent_attendance'
                    ? 'bg-[#18181b] text-white dark:bg-white dark:text-black'
                    : 'text-gray-600 hover:text-gray-950 dark:text-gray-300'
                }`}
              >
                <span>Recent Attendance</span>
              </button>
              <button
                type="button"
                disabled={busy}
                onClick={() => setActiveTab('recent_work')}
                className={`inline-flex items-center gap-1 rounded-full px-3 py-1.5 text-xs font-bold transition cursor-pointer ${
                  activeTab === 'recent_work'
                    ? 'bg-[#18181b] text-white dark:bg-white dark:text-black'
                    : 'text-gray-600 hover:text-gray-950 dark:text-gray-300'
                }`}
              >
                <span>Recent Vehicle Work</span>
              </button>
            </div>
          )}
          {canWrite && !creating && (
            <button
              type="button"
              disabled={busy}
              onClick={() => {
                create.reset();
                setNameError(null);
                setName('');
                setPhone('');
                setBranchId('');
                setRoleLabel('');
                setWageType('NONE');
                setWageRate('');
                setFaceEnrolled(false);
                setFaceSubjectRef('');
                setCreating(true);
              }}
              className="inline-flex items-center gap-1.5 rounded-full bg-[var(--theme-primary)] px-3.5 py-2 text-xs font-bold text-white shadow-xs disabled:opacity-40 cursor-pointer"
            >
              <UserPlus className="h-3.5 w-3.5" />
              <span>Add person</span>
            </button>
          )}
        </div>
      </div>

      {/* Live KPI Summary Strip */}
      {salarySummary.isSuccess && activeTab === 'workers' && (
        <section aria-label="Labour salary summary" className="grid grid-cols-2 gap-2.5 sm:grid-cols-4">
          <div className="rounded-xl border border-[#e5ddd4] bg-white p-3 dark:border-zinc-800 dark:bg-zinc-900">
            <div className="flex items-center justify-between text-[10px] font-bold uppercase tracking-wider text-gray-500">
              <span>Active Workers</span>
              <Users className="h-3.5 w-3.5 text-blue-600" />
            </div>
            <div className="mt-1 text-base font-extrabold tabular-nums text-gray-950 dark:text-white">
              {salarySummary.data.active_workers}
            </div>
            <div className="mt-0.5 text-[10px] text-gray-500">
              Today: {salarySummary.data.today_present_count} P · {salarySummary.data.today_half_day_count} H · {salarySummary.data.today_absent_count} A · {salarySummary.data.today_unmarked_count} Unmarked
            </div>
          </div>
          <div className="rounded-xl border border-[#e5ddd4] bg-white p-3 dark:border-zinc-800 dark:bg-zinc-900">
            <div className="flex items-center justify-between text-[10px] font-bold uppercase tracking-wider text-gray-500">
              <span>Earned ({salarySummary.data.month})</span>
              <Clock3 className="h-3.5 w-3.5 text-emerald-600" />
            </div>
            <div className="mt-1 text-base font-extrabold tabular-nums text-gray-950 dark:text-white">
              {fmtInr(salarySummary.data.period_earned_total)}
            </div>
            <div className="mt-0.5 text-[10px] text-gray-500">Attendance accrued wages</div>
          </div>
          <div className="rounded-xl border border-[#e5ddd4] bg-white p-3 dark:border-zinc-800 dark:bg-zinc-900">
            <div className="flex items-center justify-between text-[10px] font-bold uppercase tracking-wider text-gray-500">
              <span>Paid ({salarySummary.data.month})</span>
              <Wallet className="h-3.5 w-3.5 text-indigo-600" />
            </div>
            <div className="mt-1 text-base font-extrabold tabular-nums text-gray-950 dark:text-white">
              {fmtInr(salarySummary.data.period_paid_total)}
            </div>
            <div className="mt-0.5 text-[10px] text-gray-500">Net cash/bank salary payouts</div>
          </div>
          <div className="rounded-xl border border-[#e5ddd4] bg-white p-3 dark:border-zinc-800 dark:bg-zinc-900">
            <div className="flex items-center justify-between text-[10px] font-bold uppercase tracking-wider text-gray-500">
              <span>Net Salary Due</span>
              <IndianRupee className="h-3.5 w-3.5 text-amber-600" />
            </div>
            <div className="mt-1 text-base font-extrabold tabular-nums text-emerald-700 dark:text-emerald-400">
              {fmtInr(salarySummary.data.total_balance_due)}
            </div>
            <div className="mt-0.5 text-[10px] text-gray-500">
              Advance out: {fmtInr(salarySummary.data.total_advance_balance)}
            </div>
          </div>
        </section>
      )}

      {/* Filter Bar */}
      {(supportsSummary || supportsAttendance) && (
        <div className="flex flex-wrap items-center gap-2 rounded-xl border border-[#e5ddd4] bg-[#faf7f4]/70 p-2.5 dark:border-zinc-800 dark:bg-zinc-900/60">
          {activeTab === 'workers' && (
            <div className="relative min-w-[180px] flex-1">
              <Search className="pointer-events-none absolute left-2.5 top-2.5 h-3.5 w-3.5 text-gray-400" />
              <input
                type="search"
                aria-label="Search workers"
                placeholder="Search worker, phone or role…"
                value={searchText}
                onChange={e => { setSearchText(e.target.value); setPage(1); }}
                className="w-full rounded-lg border border-gray-300 bg-white py-1.5 pl-8 pr-3 text-xs dark:border-zinc-700 dark:bg-zinc-900 dark:text-white"
              />
            </div>
          )}
          <select
            aria-label="Filter by branch"
            disabled={busy}
            value={filterBranchId}
            onChange={e => { setFilterBranchId(e.target.value); setPage(1); }}
            className="rounded-lg border border-gray-300 bg-white px-2.5 py-1.5 text-xs dark:border-zinc-700 dark:bg-zinc-900 dark:text-white"
          >
            <option value="">All Branches</option>
            {branches.data?.results.map(b => (
              <option key={b.id} value={b.id}>{b.name}</option>
            ))}
          </select>
          {activeTab === 'workers' && (
            <div className="flex items-center gap-1.5 text-xs">
              <span className="text-[11px] font-semibold text-gray-500">Month</span>
              <input
                type="month"
                aria-label="Salary month"
                value={selectedMonth}
                onClick={e => { try { (e.currentTarget as HTMLInputElement & { showPicker?: () => void }).showPicker?.(); } catch {} }}
                onChange={e => { if (e.target.value) { setSelectedMonth(e.target.value); setAttPage(1); } }}
                className="rounded-lg border border-gray-300 bg-white px-2 py-1.5 text-xs [color-scheme:light] dark:border-zinc-700 dark:bg-zinc-900 dark:text-white dark:[color-scheme:dark]"
              />
            </div>
          )}
          {activeTab === 'attendance' && (
            <div className="flex flex-wrap items-center gap-1.5 text-xs">
              <span className="text-[11px] font-semibold text-gray-500">Date</span>
              <button
                type="button"
                disabled={busy}
                aria-label="Previous day"
                onClick={() => setAttendanceDate(prev => shiftIstDate(prev, -1))}
                className="rounded-lg border border-gray-300 bg-white px-2 py-1.5 text-xs font-bold hover:bg-gray-50 disabled:opacity-40 dark:border-zinc-700 dark:bg-zinc-900 dark:text-white cursor-pointer"
              >
                ‹
              </button>
              <input
                type="date"
                aria-label="Attendance date"
                disabled={busy}
                max={currentLocalDate()}
                value={attendanceDate}
                onChange={e => { if (e.target.value) setAttendanceDate(e.target.value); }}
                onClick={e => {
                  try {
                    (e.currentTarget as HTMLInputElement & { showPicker?: () => void }).showPicker?.();
                  } catch {}
                }}
                className="rounded-lg border border-gray-300 bg-white px-2 py-1.5 text-xs [color-scheme:light] dark:border-zinc-700 dark:bg-zinc-900 dark:text-white dark:[color-scheme:dark]"
              />
              <button
                type="button"
                disabled={busy || attendanceDate >= currentLocalDate()}
                aria-label="Next day"
                onClick={() => {
                  const next = shiftIstDate(attendanceDate, 1);
                  const today = currentLocalDate();
                  setAttendanceDate(next > today ? today : next);
                }}
                className="rounded-lg border border-gray-300 bg-white px-2 py-1.5 text-xs font-bold hover:bg-gray-50 disabled:opacity-40 dark:border-zinc-700 dark:bg-zinc-900 dark:text-white cursor-pointer"
              >
                ›
              </button>
              {attendanceDate !== currentLocalDate() && (
                <button
                  type="button"
                  disabled={busy}
                  onClick={() => setAttendanceDate(currentLocalDate())}
                  className="rounded-lg border border-[var(--theme-primary)]/40 bg-[var(--theme-primary)]/10 px-2 py-1.5 text-[11px] font-bold text-[var(--theme-primary)] cursor-pointer"
                >
                  Today
                </button>
              )}
            </div>
          )}
        </div>
      )}

      {/* Add Person Modal */}
      {creating && canWrite && (
        <div
          className="fixed inset-0 z-50 flex items-start justify-center overflow-y-auto bg-black/50 p-3 pt-6 backdrop-blur-[1px] sm:items-center sm:p-6"
          role="presentation"
          onMouseDown={event => {
            if (event.target === event.currentTarget && !busy) setCreating(false);
          }}
        >
          <form
            onSubmit={event => {
              event.preventDefault();
              if (!name.trim()) {
                setNameError('Name is required.');
                return;
              }
              setNameError(null);
              if (branchId) create.mutate();
            }}
            className="w-full max-w-lg max-h-[90vh] overflow-y-auto space-y-2.5 rounded-2xl border border-gray-200 bg-white p-5 shadow-2xl dark:border-zinc-800 dark:bg-zinc-900"
          >
            <fieldset disabled={busy} className="space-y-2.5">
              <h3 className="text-sm font-bold text-gray-950 dark:text-white">New labour person</h3>

              <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
                <div>
                  <label htmlFor="labour-name" className="mb-1 block text-xs font-medium">Name</label>
                  <input id="labour-name" required maxLength={160} value={name} onChange={event => setName(event.target.value)} className={inputClass} />
                  {nameError && <p role="alert" className="mt-0.5 text-xs text-red-600">{nameError}</p>}
                </div>
                <div>
                  <label htmlFor="labour-phone" className="mb-1 block text-xs font-medium">Phone (optional)</label>
                  <input id="labour-phone" maxLength={40} value={phone} onChange={event => setPhone(event.target.value)} className={inputClass} />
                </div>
              </div>

              <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
                <div>
                  <label htmlFor="labour-branch" className="mb-1 block text-xs font-medium">Branch</label>
                  <select id="labour-branch" value={branchId} onChange={event => setBranchId(event.target.value)} required className={inputClass}>
                    <option value="">Select branch</option>
                    {branches.data?.results.map(branch => <option key={branch.id} value={branch.id}>{branch.name}</option>)}
                  </select>
                </div>
                <div>
                  <label htmlFor="labour-role" className="mb-1 block text-xs font-medium">Role / Trade (optional)</label>
                  <input id="labour-role" maxLength={80} placeholder="e.g. Mechanic, Painter" value={roleLabel} onChange={event => setRoleLabel(event.target.value)} className={inputClass} />
                </div>
              </div>

              {branches.isPending && <p role="status" className="text-xs">Loading branches…</p>}
              {branches.isError && <p role="alert" className="text-xs text-red-600">Branches could not be loaded.</p>}
              <div className="flex gap-3 text-xs text-gray-500">
                <button type="button" disabled={!branches.data?.previous} onClick={() => { setBranchId(''); setBranchPage(p => p - 1); }} className="disabled:opacity-40">Previous</button>
                <span>Page {branchPage}</span>
                <button type="button" disabled={!branches.data?.next} onClick={() => { setBranchId(''); setBranchPage(p => p + 1); }} className="disabled:opacity-40">Next</button>
              </div>

              <div className="rounded-xl border border-[#e5ddd4] bg-[#faf7f4]/60 p-3 space-y-2 dark:border-zinc-800 dark:bg-zinc-950/40">
                <p className="text-[11px] font-bold uppercase tracking-wide text-gray-600 dark:text-gray-300">Salary / Wage Basis</p>
                <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
                  <div>
                    <label htmlFor="labour-wage-type" className="mb-1 block text-xs font-medium">Wage Type</label>
                    <select
                      id="labour-wage-type"
                      value={wageType}
                      onChange={event => {
                        const next = event.target.value as LabourWageType;
                        setWageType(next);
                        if (next === 'NONE') setWageRate('');
                      }}
                      className={inputClass}
                    >
                      <option value="DAILY">Daily Wage (per day)</option>
                      <option value="HOURLY">Hourly Wage (per hour)</option>
                      <option value="NONE">Manual Only (no fixed rate)</option>
                    </select>
                  </div>
                  {wageType !== 'NONE' && (
                    <div>
                      <label htmlFor="labour-wage-rate" className="mb-1 block text-xs font-medium">
                        {wageType === 'HOURLY' ? 'Hourly Rate (₹)' : 'Daily Rate (₹)'}
                      </label>
                      <input
                        id="labour-wage-rate"
                        type="number"
                        min="0.01"
                        step="0.01"
                        required
                        placeholder={wageType === 'HOURLY' ? '150.00' : '800.00'}
                        value={wageRate}
                        onChange={event => setWageRate(event.target.value)}
                        className={inputClass}
                      />
                    </div>
                  )}
                </div>

                <div className="space-y-2 rounded-lg border border-gray-200 bg-white/80 p-2.5 dark:border-zinc-800 dark:bg-zinc-900/60">
                  <div className="text-[11px] font-bold text-gray-700 dark:text-gray-300">
                    Old Balance / Opening Balance <span className="font-normal text-gray-500">(optional)</span>
                  </div>
                  <div className="grid grid-cols-2 gap-1.5 rounded-md bg-gray-100 p-0.5 dark:bg-zinc-800">
                    <button
                      type="button"
                      onClick={() => setObType('payable')}
                      className={`h-7 rounded text-[11px] font-bold transition cursor-pointer ${
                        obType === 'payable' ? 'bg-emerald-600 text-white' : 'text-gray-600 dark:text-gray-300'
                      }`}
                    >
                      Payable (To Give)
                    </button>
                    <button
                      type="button"
                      onClick={() => setObType('receivable')}
                      className={`h-7 rounded text-[11px] font-bold transition cursor-pointer ${
                        obType === 'receivable' ? 'bg-amber-600 text-white' : 'text-gray-600 dark:text-gray-300'
                      }`}
                    >
                      Receivable (Advance)
                    </button>
                  </div>
                  <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
                    <input
                      type="number"
                      min="0"
                      step="0.01"
                      aria-label="Opening balance amount"
                      placeholder="0.00"
                      value={obAmount}
                      onChange={event => setObAmount(event.target.value)}
                      className={inputClass}
                    />
                    <input
                      maxLength={250}
                      aria-label="Opening balance note"
                      placeholder="Note (optional)"
                      value={obNote}
                      onChange={event => setObNote(event.target.value)}
                      className={inputClass}
                    />
                  </div>
                </div>

                <div className="flex flex-wrap items-center gap-3 pt-1">
                  <label className="inline-flex items-center gap-1.5 text-xs font-medium cursor-pointer">
                    <input
                      type="checkbox"
                      checked={faceEnrolled}
                      onChange={event => setFaceEnrolled(event.target.checked)}
                    />
                    <span>Face Attendance Ready</span>
                  </label>
                  {faceEnrolled && (
                    <input
                      aria-label="Face Subject Ref"
                      maxLength={120}
                      placeholder="Camera / Face ID Ref (optional)"
                      value={faceSubjectRef}
                      onChange={event => setFaceSubjectRef(event.target.value)}
                      className="flex-1 min-w-[160px] rounded-lg border border-gray-300 bg-white px-2.5 py-1 text-xs dark:border-zinc-700 dark:bg-zinc-900"
                    />
                  )}
                </div>
              </div>

              {create.isError && <p role="alert" className="text-xs text-red-600">{create.error instanceof Error ? create.error.message : 'Could not save.'}</p>}
              <div className="flex gap-2 pt-1">
                <button type="submit" className="rounded-lg bg-[var(--theme-primary)] px-4 py-2 text-xs font-bold text-white">Save</button>
                <button type="button" onClick={() => setCreating(false)} className="rounded-lg border border-gray-300 px-4 py-2 text-xs font-semibold">Cancel</button>
              </div>
            </fieldset>
          </form>
        </div>
      )}

      {/* TAB 1: WORKERS & SALARY LEDGER */}
      {activeTab === 'workers' && (
        <>
          {people.isPending && <p role="status" className="text-xs">Loading labour people…</p>}
          {people.isError && (
            <p role="alert" className="text-xs text-red-600">
              Labour records could not be loaded. <button type="button" onClick={() => void people.refetch()} className="underline">Retry</button>
            </p>
          )}
          {people.isSuccess && (
            <section aria-label="Labour people" className="overflow-hidden rounded-xl border border-[#e5ddd4] bg-white dark:border-zinc-800 dark:bg-zinc-900">
              {enrichedPeople.length === 0 && <p className="p-4 text-xs text-gray-500">No labour people found.</p>}
              {enrichedPeople.map(person => {
                const bal = Number(person.balance_due ?? '0');
                return (
                  <div key={person.id} className="flex flex-wrap items-center justify-between gap-2 border-b border-gray-100 p-3 last:border-0 hover:bg-[#faf7f4]/60 dark:border-zinc-800 dark:hover:bg-zinc-800/40">
                    <button
                      type="button"
                      disabled={busy}
                      onClick={() => {
                        setSelectedId(person.id);
                        setSelectedFallback(person);
                        setPaymentPage(1);
                        setAttPage(1);
                        setPaying(false);
                        setEditing(false);
                        setEditNameError(null);
                        changeStatus.reset();
                        payment.reset();
                        update.reset();
                      }}
                      className="flex min-w-[200px] flex-1 items-center justify-between gap-3 text-left text-xs cursor-pointer"
                    >
                      <span className="min-w-0">
                        <span className="flex flex-wrap items-center gap-1.5">
                          <strong className="text-gray-950 dark:text-white">{person.name}</strong>
                          {person.role_label && (
                            <span className="rounded-full border border-[#e5ddd4] bg-[#faf7f4] px-2 py-0.5 text-[10px] font-semibold text-gray-700 dark:border-zinc-700 dark:bg-zinc-800 dark:text-gray-300">
                              {person.role_label}
                            </span>
                          )}
                          {person.face_enrolled && (
                            <span title="Face Recognition Ready" className="inline-flex items-center gap-0.5 rounded-full bg-blue-50 px-1.5 py-0.5 text-[9px] font-bold text-blue-700 dark:bg-blue-950/50 dark:text-blue-300">
                              <ScanFace className="h-2.5 w-2.5" />
                              <span>Face</span>
                            </span>
                          )}
                        </span>
                        <span className="mt-0.5 block text-[11px] text-gray-500 dark:text-gray-400">
                          {person.branch_name}
                          {person.phone ? ` · ${person.phone}` : ''}
                          {person.wage_type ? ` · ${wageLabel(person)}` : ''}
                        </span>
                      </span>

                      <span className="flex shrink-0 items-center gap-4 text-right">
                        {person.earned_total !== undefined && (
                          <span className="hidden sm:block tabular-nums">
                            <span className="block text-[9px] font-bold uppercase text-gray-400">Earned / Paid</span>
                            <span className="font-semibold text-gray-800 dark:text-gray-200">
                              {fmtInr(person.earned_total)} / {fmtInr(person.paid_total)}
                            </span>
                          </span>
                        )}
                        {person.balance_due !== undefined && (
                          <span className="tabular-nums">
                            <span className="block text-[9px] font-bold uppercase text-gray-400">
                              {bal < 0 ? 'Advance' : 'Balance Due'}
                            </span>
                            <span className={`font-extrabold ${bal > 0 ? 'text-emerald-700 dark:text-emerald-400' : bal < 0 ? 'text-amber-700 dark:text-amber-400' : 'text-gray-500'}`}>
                              {bal < 0 ? fmtInr(Math.abs(bal).toFixed(2)) : fmtInr(person.balance_due)}
                            </span>
                          </span>
                        )}
                        <span className={`rounded-full px-2 py-0.5 text-[10px] font-bold ${person.is_active ? 'bg-emerald-50 text-emerald-700 dark:bg-emerald-950/40 dark:text-emerald-300' : 'bg-gray-100 text-gray-500 dark:bg-zinc-800'}`}>
                          {person.is_active ? 'Active' : 'Inactive'}
                        </span>
                      </span>
                    </button>

                    {canWrite && accountingOn && person.is_active && (
                      <button
                        type="button"
                        disabled={busy}
                        onClick={() => {
                          setSelectedId(person.id);
                          setSelectedFallback(person);
                          setPaymentPage(1);
                          setAttPage(1);
                          openPaymentFor(person);
                        }}
                        className="rounded-lg border border-[#e5ddd4] bg-[#faf7f4] px-2.5 py-1.5 text-[11px] font-bold text-gray-900 hover:bg-white dark:border-zinc-700 dark:bg-zinc-800 dark:text-white cursor-pointer"
                      >
                        {bal > 0 ? 'Pay Salary' : 'Pay / Advance'}
                      </button>
                    )}
                  </div>
                );
              })}
              <div className="flex items-center justify-between gap-3 border-t border-gray-100 px-3 py-2.5 text-xs dark:border-zinc-800">
                <span className="text-gray-500">Page {page}</span>
                <div className="flex gap-2">
                  <button type="button" disabled={!people.data.previous} onClick={() => setPage(p => p - 1)} className="rounded border border-gray-200 px-2.5 py-1 disabled:opacity-40 dark:border-zinc-700">Previous</button>
                  <button type="button" disabled={!people.data.next} onClick={() => setPage(p => p + 1)} className="rounded border border-gray-200 px-2.5 py-1 disabled:opacity-40 dark:border-zinc-700">Next</button>
                </div>
              </div>
            </section>
          )}
        </>
      )}

      {/* TAB 2: DAILY ATTENDANCE ROLL-CALL */}
      {activeTab === 'attendance' && supportsAttendance && (
        <section aria-label="Daily attendance roll-call" className="space-y-2.5 rounded-xl border border-[#e5ddd4] bg-white p-3.5 dark:border-zinc-800 dark:bg-zinc-900">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div>
              <h3 className="text-xs font-extrabold text-gray-950 dark:text-white">
                Roll-Call for {attendanceDate}
              </h3>
              <p className="text-[11px] text-gray-500">
                Mark Present / Half Day / Absent manually (no Face ID needed). Face Recognition syncs into this same sheet when enabled.
              </p>
            </div>
            {canWrite && dailyAttendance.isSuccess && dailyAttendance.data.results.length > 0 && (
              <div className="flex flex-wrap items-center gap-2">
                <button
                  type="button"
                  disabled={busy}
                  onClick={() => {
                    const next: Record<string, DraftMark> = {};
                    for (const row of dailyAttendance.data.results) {
                      const p = row.person;
                      const att = row.attendance;
                      next[p.id] = {
                        status: 'PRESENT',
                        worked_hours: p.wage_type === 'HOURLY' ? (att?.worked_hours && Number(att.worked_hours) > 0 ? att.worked_hours : '8.00') : (att?.worked_hours ?? '0.00'),
                        note: att?.note ?? '',
                        expected_revision_version: att?.revision_version ?? null,
                      };
                    }
                    setDraftMarks(next);
                  }}
                  className="rounded-lg border border-gray-300 px-2.5 py-1.5 text-[11px] font-bold hover:bg-gray-50 dark:border-zinc-700 cursor-pointer"
                >
                  Mark All Present
                </button>
                <button
                  type="button"
                  disabled={busy || Object.keys(draftMarks).length === 0}
                  onClick={beginAttendanceSave}
                  className="rounded-lg bg-[var(--theme-primary)] px-3.5 py-1.5 text-[11px] font-bold text-white disabled:opacity-40 cursor-pointer"
                >
                  {saveBulkAttendance.isPending ? 'Saving…' : `Save Attendance (${Object.keys(draftMarks).length})`}
                </button>
              </div>
            )}
          </div>

          {attendanceSavedMsg && (
            <p role="status" className="flex items-center gap-1.5 rounded-lg border border-emerald-200 bg-emerald-50 px-3 py-2 text-xs font-semibold text-emerald-800 dark:border-emerald-900 dark:bg-emerald-950/40 dark:text-emerald-300">
              <CheckCircle2 className="h-4 w-4 shrink-0" />
              <span>{attendanceSavedMsg}</span>
            </p>
          )}
          {saveBulkAttendance.isError && (
            <p role="alert" className="text-xs text-red-600">
              {saveBulkAttendance.error instanceof Error ? saveBulkAttendance.error.message : 'Attendance could not be saved.'}
            </p>
          )}
          {reviewAbsence.isError && (
            <p role="alert" className="text-xs text-red-600">{reviewAbsence.error instanceof Error ? reviewAbsence.error.message : 'Could not review work. Try again.'}</p>
          )}

          {dailyAttendance.isPending && <p role="status" className="text-xs">Loading roll-call…</p>}
          {dailyAttendance.isError && <p role="alert" className="text-xs text-red-600">Attendance list could not be loaded.</p>}
          {dailyAttendance.isSuccess && (
            <div className="divide-y divide-gray-100 dark:divide-zinc-800">
              {dailyAttendance.data.results.length === 0 && (
                <p className="py-4 text-center text-xs text-gray-500">No active workers found for this branch.</p>
              )}
              {dailyAttendance.data.results.map(({ person, attendance }) => {
                const draft = draftMarks[person.id];
                const curStatus = draft?.status ?? attendance?.status;
                const curHours = draft?.worked_hours ?? attendance?.worked_hours ?? (person.wage_type === 'HOURLY' ? '8.00' : '0.00');
                const setRowMark = (nextStatus: LabourAttendanceStatus, hoursOverride?: string) => {
                  setAttendanceSavedMsg(null);
                  let nextHours = hoursOverride ?? curHours;
                  if (person.wage_type === 'HOURLY' && hoursOverride === undefined) {
                    if (nextStatus === 'ABSENT') nextHours = '0.00';
                    else if (Number(curHours) <= 0) nextHours = nextStatus === 'HALF_DAY' ? '4.00' : '8.00';
                  }
                  setDraftMarks(prev => ({
                    ...prev,
                    [person.id]: {
                      status: nextStatus,
                      worked_hours: nextHours,
                      note: prev[person.id]?.note ?? attendance?.note ?? '',
                      expected_revision_version: attendance?.revision_version ?? null,
                    },
                  }));
                };

                return (
                  <div key={person.id} className="flex flex-wrap items-center justify-between gap-2.5 py-2.5 text-xs">
                    <div className="min-w-[170px] flex-1">
                      <div className="flex flex-wrap items-center gap-1.5">
                        <strong className="text-gray-950 dark:text-white">{person.name}</strong>
                        <span className="rounded-full bg-gray-100 px-2 py-0.5 text-[10px] font-semibold text-gray-600 dark:bg-zinc-800 dark:text-gray-300">
                          {person.branch_name}
                        </span>
                        <span className="text-[10px] font-semibold text-gray-500">{wageLabel(person)}</span>
                        {attendance?.source === 'FACE_RECOGNITION' && (
                          <span className="inline-flex items-center gap-0.5 rounded-full bg-blue-50 px-1.5 py-0.5 text-[9px] font-bold text-blue-700">
                            <ScanFace className="h-2.5 w-2.5" />
                            <span>Face</span>
                          </span>
                        )}
                      </div>
                      <div className="mt-0.5 text-[10px] text-gray-500">
                        {attendance
                          ? `Saved: ${attendance.status.replace('_', ' ')} · Earned ${fmtInr(attendance.earned_amount)}${attendance.note ? ` · ${attendance.note}` : ''}`
                          : 'Not marked yet'}
                      </div>
                    </div>

                    <div className="flex flex-wrap items-center gap-1.5">
                      {(['PRESENT', 'HALF_DAY', 'ABSENT'] as const).map(opt => {
                        const active = curStatus === opt;
                        const label = opt === 'PRESENT' ? 'Present' : opt === 'HALF_DAY' ? 'Half Day' : 'Absent';
                        const cls = active
                          ? opt === 'PRESENT'
                            ? 'bg-emerald-600 text-white border-emerald-600'
                            : opt === 'HALF_DAY'
                              ? 'bg-amber-500 text-white border-amber-500'
                              : 'bg-rose-600 text-white border-rose-600'
                          : 'border-gray-300 bg-white text-gray-700 hover:bg-gray-50 dark:border-zinc-700 dark:bg-zinc-900 dark:text-gray-200';
                        return (
                          <button
                            key={opt}
                            type="button"
                            disabled={!canWrite || busy}
                            onClick={() => setRowMark(opt)}
                            className={`rounded-lg border px-2.5 py-1 text-[11px] font-bold transition cursor-pointer disabled:opacity-50 ${cls}`}
                          >
                            {label}
                          </button>
                        );
                      })}

                      {person.wage_type === 'HOURLY' && (
                        <input
                          type="number"
                          min="0"
                          max="24"
                          step="0.25"
                          aria-label={`Hours for ${person.name}`}
                          disabled={!canWrite || busy || curStatus === 'ABSENT'}
                          value={curStatus === 'ABSENT' ? '0.00' : curHours}
                          onChange={e => setRowMark(curStatus ?? 'PRESENT', e.target.value)}
                          className="w-16 rounded-lg border border-gray-300 bg-white px-2 py-1 text-xs tabular-nums dark:border-zinc-700 dark:bg-zinc-900"
                        />
                      )}
                    </div>
                  </div>
                );
              })}
            </div>
          )}
          {canWrite && dailyAttendance.isSuccess && Object.keys(draftMarks).length > 0 && (
            <div className="sticky bottom-2 z-20 flex items-center justify-between gap-2 rounded-xl border border-[#e5ddd4] bg-white/95 px-3 py-2 shadow-lg backdrop-blur-md dark:border-zinc-700 dark:bg-zinc-900/95">
              <span className="text-xs font-bold text-gray-700 dark:text-gray-200">
                {Object.keys(draftMarks).length} unsaved change{Object.keys(draftMarks).length === 1 ? '' : 's'}
              </span>
              <button
                type="button"
                disabled={busy}
                onClick={beginAttendanceSave}
                className="min-h-9 rounded-lg bg-[var(--theme-primary)] px-4 text-xs font-bold text-white disabled:opacity-40 cursor-pointer"
              >
                {saveBulkAttendance.isPending ? 'Saving…' : `Save Changes (${Object.keys(draftMarks).length})`}
              </button>
            </div>
          )}
        </section>
      )}

      {/* TAB 3: RECENT ATTENDANCE (SEPARATE) */}
      {activeTab === 'recent_attendance' && supportsAttendance && (
        <LabourRecentTab
          mode="attendance"
          companyId={companyId}
          userId={userId}
          branchId={filterBranchId || undefined}
          canWrite={canWrite}
          onOpenAttendanceDate={date => {
            setAttendanceDate(date);
            setActiveTab('attendance');
          }}
        />
      )}

      {/* TAB 4: RECENT VEHICLE WORK (SEPARATE) */}
      {activeTab === 'recent_work' && supportsAttendance && (
        <LabourRecentTab
          mode="vehicle_work"
          companyId={companyId}
          userId={userId}
          branchId={filterBranchId || undefined}
          canWrite={canWrite}
          onOpenAttendanceDate={date => {
            setAttendanceDate(date);
            setActiveTab('attendance');
          }}
        />
      )}

      {/* WORKER DETAIL & SALARY POPUP MODAL */}
      {selected && (
        <div
          className="fixed inset-0 z-40 flex items-start justify-center overflow-y-auto bg-black/50 p-3 pt-6 backdrop-blur-[1px] sm:items-center sm:p-6"
          role="presentation"
          onMouseDown={event => {
            if (event.target === event.currentTarget && !busy) {
              setSelectedId(null);
              setSelectedFallback(null);
              setDetailTab('overview');
            }
          }}
        >
          <section
            role="dialog"
            aria-modal="true"
            aria-label="Labour details"
            onKeyDown={event => {
              if (event.key === 'Escape' && !busy) {
                event.preventDefault();
                setSelectedId(null);
                setSelectedFallback(null);
                setDetailTab('overview');
              }
            }}
            className="w-full max-w-2xl max-h-[90vh] overflow-y-auto space-y-3 rounded-2xl border border-gray-200 bg-white p-5 shadow-2xl dark:border-zinc-800 dark:bg-zinc-900"
          >
            <div className="flex justify-between gap-2">
              <div>
                <h3 className="text-sm font-bold text-gray-950 dark:text-white">
                  {selected.name} · {selected.branch_name}
                </h3>
                <p className="text-[11px] text-gray-500">
                  {selected.role_label ? `${selected.role_label} · ` : ''}
                  {wageLabel(selected)}
                  {selected.face_enrolled ? ` · Face ID: ${selected.face_subject_ref || 'Ready'}` : ''}
                </p>
              </div>
              <button
                type="button"
                disabled={busy}
                onClick={() => {
                  setSelectedId(null);
                  setSelectedFallback(null);
                  setDetailTab('overview');
                }}
                className="text-xs font-semibold text-gray-500 hover:text-gray-900 dark:hover:text-white cursor-pointer"
              >
                Close
              </button>
            </div>

            {selected.earned_total !== undefined && (
              <div className="grid grid-cols-3 gap-2 rounded-xl border border-[#e5ddd4] bg-[#faf7f4] p-2.5 text-xs dark:border-zinc-800 dark:bg-zinc-950/60">
                <div>
                  <span className="block text-[10px] font-bold uppercase text-gray-500">Total Earned</span>
                  <strong className="tabular-nums text-gray-950 dark:text-white">{fmtInr(selected.earned_total)}</strong>
                </div>
                <div>
                  <span className="block text-[10px] font-bold uppercase text-gray-500">Total Paid</span>
                  <strong className="tabular-nums text-gray-950 dark:text-white">{fmtInr(selected.paid_total)}</strong>
                </div>
                <div>
                  <span className="block text-[10px] font-bold uppercase text-gray-500">
                    {Number(selected.balance_due ?? '0') < 0 ? 'Advance Balance' : 'Balance Due'}
                  </span>
                  <strong className={`tabular-nums ${Number(selected.balance_due ?? '0') > 0 ? 'text-emerald-700 dark:text-emerald-400' : Number(selected.balance_due ?? '0') < 0 ? 'text-amber-700' : 'text-gray-600'}`}>
                    {Number(selected.balance_due ?? '0') < 0
                      ? fmtInr(Math.abs(Number(selected.balance_due)).toFixed(2))
                      : fmtInr(selected.balance_due)}
                  </strong>
                  {Number(selected.opening_balance ?? '0') !== 0 && (
                    <span className="mt-0.5 block text-[10px] font-semibold text-gray-500">
                      Old Bal: {Number(selected.opening_balance) < 0
                        ? `${fmtInr(Math.abs(Number(selected.opening_balance)).toFixed(2))} (Adv)`
                        : `${fmtInr(selected.opening_balance)} (Due)`}
                      {selected.opening_balance_note ? ` · ${selected.opening_balance_note}` : ''}
                    </span>
                  )}
                </div>
              </div>
            )}

            <div className="flex flex-wrap gap-2">
              {canWrite && (
                <>
                  <button type="button" disabled={busy} onClick={() => { setDetailTab('overview'); openEditFor(selected); }} className="rounded-lg border border-gray-300 px-3 py-2 text-xs font-semibold dark:border-zinc-700 cursor-pointer">
                    Edit details
                  </button>
                  <button type="button" disabled={busy} onClick={() => changeStatus.mutate(selected)} className="rounded-lg border border-gray-300 px-3 py-2 text-xs font-semibold dark:border-zinc-700 cursor-pointer">
                    {selected.is_active ? 'Deactivate' : 'Activate'}
                  </button>
                  <button
                    type="button"
                    disabled={busy}
                    onClick={() => { deletePerson.reset(); setDeleteMessage(null); setDeleteTarget(selected); }}
                    className="rounded-lg border border-red-300 px-3 py-2 text-xs font-semibold text-red-700 hover:bg-red-50 dark:border-red-900 dark:text-red-400 dark:hover:bg-red-950/40 cursor-pointer"
                  >
                    Delete
                  </button>
                  {selected.is_active && accountingOn && (
                    <button type="button" disabled={busy} onClick={() => { setDetailTab('overview'); openPaymentFor(selected); }} className="rounded-lg bg-[#18181b] px-3 py-2 text-xs font-bold text-white dark:bg-white dark:text-black cursor-pointer">
                      Record payment
                    </button>
                  )}
                </>
              )}
              {labourOn && currentCompany?.roles?.some(role => role === 'owner' || role === 'accountant') && (
                <button type="button" disabled={busy} onClick={() => setOvertimePerson(selected)} className="rounded-lg border border-gray-300 px-3 py-2 text-xs font-bold dark:border-zinc-700 cursor-pointer">
                  Overtime
                </button>
              )}
            </div>
            {changeStatus.isError && <p role="alert" className="text-xs text-red-600">{changeStatus.error instanceof Error ? changeStatus.error.message : 'Status change failed.'}</p>}
            {deleteMessage && <p role="status" className="rounded-lg border border-emerald-200 bg-emerald-50 px-3 py-2 text-xs text-emerald-800 dark:border-emerald-900/50 dark:bg-emerald-950/30 dark:text-emerald-300">{deleteMessage}</p>}

            <div role="tablist" aria-label="Worker detail tabs" className="flex gap-1.5 border-b border-gray-200 pb-2 dark:border-zinc-800">
              {([
                { id: 'overview' as const, label: 'Overview' },
                ...(supportsPersonAtt ? [{ id: 'attendance' as const, label: `Attendance (${selectedMonth})` }] : []),
                { id: 'payments' as const, label: 'Payments' },
              ]).map(tab => (
                <button
                  key={tab.id}
                  type="button"
                  role="tab"
                  aria-selected={detailTab === tab.id}
                  onClick={() => setDetailTab(tab.id)}
                  className={`rounded-full px-3 py-1 text-xs font-bold transition cursor-pointer ${
                    detailTab === tab.id
                      ? 'bg-[#18181b] text-white dark:bg-white dark:text-black'
                      : 'border border-gray-200 bg-gray-50 text-gray-600 hover:bg-gray-100 dark:border-zinc-700 dark:bg-zinc-800 dark:text-gray-300'
                  }`}
                >
                  {tab.label}
                </button>
              ))}
            </div>

            {detailTab === 'overview' && selected.open_salary_credit && Number(selected.open_salary_credit) > 0 && (
              <SalaryCreditList key={selected.id} companyId={companyId} userId={userId} personId={selected.id} canApply={!!canWrite} />
            )}

            {/* Edit Form */}
            {detailTab === 'overview' && editing && canWrite && (
              <form
                onSubmit={event => {
                  event.preventDefault();
                  if (!editName.trim()) {
                    setEditNameError('Name is required.');
                    return;
                  }
                  setEditNameError(null);
                  if (!editChanged && !busy) update.mutate(selected);
                }}
                className="space-y-2 rounded-xl border border-gray-200 p-3 dark:border-zinc-800"
              >
                <fieldset disabled={busy} className="space-y-2">
                  <h4 className="text-xs font-bold">Edit labour details</h4>
                  <label htmlFor="labour-edit-name" className="block text-xs">Name</label>
                  <input id="labour-edit-name" required maxLength={160} value={editName} onChange={event => setEditName(event.target.value)} className={inputClass} />
                  {editNameError && <p role="alert" className="text-xs text-red-600">{editNameError}</p>}
                  <label htmlFor="labour-edit-phone" className="block text-xs">Phone (optional)</label>
                  <input id="labour-edit-phone" maxLength={40} value={editPhone} onChange={event => setEditPhone(event.target.value)} className={inputClass} />

                  <div className="grid grid-cols-1 gap-2 sm:grid-cols-3">
                    <div>
                      <label htmlFor="labour-edit-role" className="block text-xs">Role / Trade</label>
                      <input id="labour-edit-role" maxLength={80} value={editRoleLabel} onChange={event => setEditRoleLabel(event.target.value)} className={inputClass} />
                    </div>
                    <div>
                      <label htmlFor="labour-edit-wage-type" className="block text-xs">Wage Type</label>
                      <select
                        id="labour-edit-wage-type"
                        value={editWageType}
                        onChange={e => {
                          const v = e.target.value as LabourWageType;
                          setEditWageType(v);
                          if (v === 'NONE') setEditWageRate('');
                        }}
                        className={inputClass}
                      >
                        <option value="NONE">Manual Only</option>
                        <option value="DAILY">Daily Wage</option>
                        <option value="HOURLY">Hourly Wage</option>
                      </select>
                    </div>
                    {editWageType !== 'NONE' && (
                      <div>
                        <label htmlFor="labour-edit-wage-rate" className="block text-xs">Wage Rate (₹)</label>
                        <input id="labour-edit-wage-rate" type="number" min="0.01" step="0.01" required value={editWageRate} onChange={e => setEditWageRate(e.target.value)} className={inputClass} />
                      </div>
                    )}
                  </div>
                  {(editWageType !== (selected.wage_type ?? 'NONE') || (editWageRate || '0.00') !== (selected.wage_rate ?? '0.00')) && (
                    <input
                      aria-label="Wage change reason"
                      maxLength={300}
                      placeholder="Wage change note (optional)"
                      value={editWageNote}
                      onChange={e => setEditWageNote(e.target.value)}
                      className={inputClass}
                    />
                  )}
                  <div className="space-y-2 rounded-lg border border-gray-200 bg-white/80 p-2.5 dark:border-zinc-800 dark:bg-zinc-900/60">
                    <div className="text-[11px] font-bold text-gray-700 dark:text-gray-300">
                      Old Balance / Opening Balance <span className="font-normal text-gray-500">(optional)</span>
                    </div>
                    <div className="grid grid-cols-2 gap-1.5 rounded-md bg-gray-100 p-0.5 dark:bg-zinc-800">
                      <button
                        type="button"
                        onClick={() => setEditObType('payable')}
                        className={`h-7 rounded text-[11px] font-bold transition cursor-pointer ${
                          editObType === 'payable' ? 'bg-emerald-600 text-white' : 'text-gray-600 dark:text-gray-300'
                        }`}
                      >
                        Payable (To Give)
                      </button>
                      <button
                        type="button"
                        onClick={() => setEditObType('receivable')}
                        className={`h-7 rounded text-[11px] font-bold transition cursor-pointer ${
                          editObType === 'receivable' ? 'bg-amber-600 text-white' : 'text-gray-600 dark:text-gray-300'
                        }`}
                      >
                        Receivable (Advance)
                      </button>
                    </div>
                    <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
                      <input
                        type="number"
                        min="0"
                        step="0.01"
                        aria-label="Edit opening balance amount"
                        placeholder="0.00"
                        value={editObAmount}
                        onChange={e => setEditObAmount(e.target.value)}
                        className={inputClass}
                      />
                      <input
                        maxLength={250}
                        aria-label="Edit opening balance note"
                        placeholder="Note (optional)"
                        value={editObNote}
                        onChange={e => setEditObNote(e.target.value)}
                        className={inputClass}
                      />
                    </div>
                  </div>
                  <div className="flex flex-wrap items-center gap-3 pt-1">
                    <label className="inline-flex items-center gap-1.5 text-xs">
                      <input type="checkbox" checked={editFaceEnrolled} onChange={e => setEditFaceEnrolled(e.target.checked)} />
                      <span>Face Attendance Ready</span>
                    </label>
                    {editFaceEnrolled && (
                      <input
                        aria-label="Face Subject Ref"
                        maxLength={120}
                        placeholder="Camera / Face ID Ref"
                        value={editFaceRef}
                        onChange={e => setEditFaceRef(e.target.value)}
                        className="flex-1 min-w-[140px] rounded-lg border border-gray-300 px-2.5 py-1 text-xs dark:border-zinc-700 dark:bg-zinc-900"
                      />
                    )}
                  </div>

                  {editChanged && <p role="alert" className="text-xs text-red-600">Labour details changed. Cancel and reopen the form to review the latest information.</p>}
                  {update.isError && <p role="alert" className="text-xs text-red-600">{update.error instanceof Error ? update.error.message : 'Details could not be saved.'}</p>}
                  <div className="flex gap-2">
                    <button type="submit" disabled={editChanged} className="rounded bg-[var(--theme-primary)] px-3 py-2 text-xs text-white disabled:opacity-40">Save details</button>
                    <button type="button" onClick={() => setEditing(false)} className="rounded border border-gray-300 px-3 py-2 text-xs">Cancel</button>
                  </div>
                </fieldset>
              </form>
            )}

            {/* Payment Form */}
            {detailTab === 'overview' && paying && canWrite && accountingOn && (
              <form
                onSubmit={event => {
                  event.preventDefault();
                  if (accountId && amount && effectiveAt) payment.mutate(selected);
                }}
                className="space-y-2 rounded-xl border border-gray-200 p-3 dark:border-zinc-800"
              >
                <fieldset disabled={busy} className="space-y-2">
                  <h4 className="text-xs font-bold">Actual labour payment</h4>
                  <label htmlFor="labour-account" className="block text-xs">Cash / Bank account</label>
                  <select id="labour-account" value={accountId} onChange={event => setAccountId(event.target.value)} required className={inputClass}>
                    <option value="">Select account</option>
                    {accounts.data?.filter(account => account.is_active).map(account => <option key={account.id} value={account.id}>{account.label} · {account.account_type}</option>)}
                  </select>
                  {accounts.isPending && <p role="status" className="text-xs">Loading accounts…</p>}
                  {accounts.isError && <p role="alert" className="text-xs text-red-600">Accounts could not be loaded.</p>}
                  <label htmlFor="labour-amount" className="block text-xs">Amount</label>
                  <input id="labour-amount" type="number" min="0.01" step="0.01" required value={amount} onChange={event => setAmount(event.target.value)} className={inputClass} />
                  <label htmlFor="labour-date" className="block text-xs">Payment date and time</label>
                  <input
                    id="labour-date"
                    type="datetime-local"
                    required
                    value={effectiveAt}
                    onClick={event => { try { (event.currentTarget as HTMLInputElement & { showPicker?: () => void }).showPicker?.(); } catch {} }}
                    onChange={event => { if (event.target.value) setEffectiveAt(event.target.value); }}
                    className={`${inputClass} [color-scheme:light] dark:[color-scheme:dark]`}
                  />
                  <label htmlFor="labour-note" className="block text-xs">Note (optional)</label>
                  <input id="labour-note" maxLength={500} value={note} onChange={event => setNote(event.target.value)} className={inputClass} />
                  {payment.isError && <p role="alert" className="text-xs text-red-600">{payment.error instanceof Error ? payment.error.message : 'Payment failed.'}</p>}
                  <div className="flex gap-2">
                    <button type="submit" disabled={!accounts.isSuccess} className="rounded bg-[var(--theme-primary)] px-3 py-2 text-xs text-white disabled:opacity-40">Record payment</button>
                    <button type="button" onClick={() => setPaying(false)} className="rounded border border-gray-300 px-3 py-2 text-xs">Cancel</button>
                  </div>
                </fieldset>
              </form>
            )}

            {/* Attendance History inside modal */}
            {detailTab === 'attendance' && supportsPersonAtt && (
              <div className="space-y-2 pt-1">
                {personAtt.isPending && <p role="status" className="text-xs">Loading attendance…</p>}
                {personAtt.isError && (
                  <p role="alert" className="text-xs text-red-600">
                    Attendance could not be loaded.{' '}
                    <button type="button" className="underline" onClick={() => void personAtt.refetch()}>
                      Retry
                    </button>
                  </p>
                )}
                {personAtt.isSuccess && (
                  <>
                    {personAtt.data.results.length === 0 ? (
                      <p className="text-xs text-gray-500">No attendance logged for {selectedMonth}.</p>
                    ) : (
                      <ul className="max-h-60 overflow-y-auto divide-y divide-gray-100 text-xs dark:divide-zinc-800">
                        {personAtt.data.results.map(att => (
                          <li key={att.id} className="flex items-center justify-between gap-2 py-1.5">
                            <span>
                              <strong>{att.attendance_date}</strong> · {att.status.replace('_', ' ')}
                              {att.wage_type_snapshot === 'HOURLY' ? ` (${att.worked_hours}h)` : ''}
                              {att.source === 'FACE_RECOGNITION' ? ' · Face' : ''}
                              {att.note ? ` · ${att.note}` : ''}
                            </span>
                            <span className="font-bold tabular-nums">{fmtInr(att.earned_amount)}</span>
                          </li>
                        ))}
                      </ul>
                    )}
                    {(personAtt.data.previous || personAtt.data.next) && (
                      <div className="flex gap-3 text-xs pt-1">
                        <button type="button" disabled={busy || !personAtt.data.previous} onClick={() => setAttPage(p => Math.max(1, p - 1))} className="disabled:opacity-40 cursor-pointer">Previous</button>
                        <span>Page {attPage}</span>
                        <button type="button" disabled={busy || !personAtt.data.next} onClick={() => setAttPage(p => p + 1)} className="disabled:opacity-40 cursor-pointer">Next</button>
                      </div>
                    )}
                  </>
                )}
              </div>
            )}

            {/* Payment History */}
            {detailTab === 'payments' && (
              <div className="space-y-2 pt-1">
                {payments.isPending && <p role="status" className="text-xs">Loading payments…</p>}
                {payments.isError && <p role="alert" className="text-xs text-red-600">Payments could not be loaded.</p>}
                {payments.isSuccess && (
                  <>
                    <ul className="space-y-3 text-xs">
                      {payments.data.results.map(row => (
                        <li key={row.id} className="space-y-2 rounded-lg border border-gray-100 p-2.5 dark:border-zinc-800">
                          <p>
                            {row.is_void ? 'Voided payment' : `₹${row.amount}`} · {new Date(row.effective_at).toLocaleString()}
                            {row.note ? ` · ${row.note}` : ''}
                          </p>
                          <LabourPaymentCorrection
                            companyId={companyId}
                            userId={userId}
                            personId={selected.id}
                            payment={row}
                            disabled={busy}
                            canCorrect={!!canWrite && accountingOn}
                            onBusyChange={setCorrectionBusy}
                          />
                        </li>
                      ))}
                    </ul>
                    {payments.data.results.length === 0 && <p className="text-xs text-gray-500">No payments recorded.</p>}
                    <div className="flex gap-3 text-xs">
                      <button type="button" disabled={busy || !payments.data.previous} onClick={() => setPaymentPage(p => p - 1)} className="disabled:opacity-40 cursor-pointer">Previous</button>
                      <span>Page {paymentPage}</span>
                      <button type="button" disabled={busy || !payments.data.next} onClick={() => setPaymentPage(p => p + 1)} className="disabled:opacity-40 cursor-pointer">Next</button>
                    </div>
                  </>
                )}
              </div>
            )}
          </section>
        </div>
      )}
      {overtimePerson && companyId && userId && (
        <OvertimeModal companyId={companyId} userId={userId} canManageCredit={Boolean(currentCompany?.roles?.includes('accountant'))} initialPerson={{ id: overtimePerson.id, name: overtimePerson.name }} onClose={() => setOvertimePerson(null)} />
      )}
      {absenceReview && (
        <AbsenceReviewDialog
          preview={absenceReview.preview}
          busy={saveBulkAttendance.isPending}
          error={saveBulkAttendance.isError ? (saveBulkAttendance.error instanceof Error ? saveBulkAttendance.error.message : 'Attendance could not be saved.') : null}
          onCancel={() => { setAbsenceReview(null); saveBulkAttendance.reset(); }}
          onConfirm={choices => {
            const reviews = new Map(absenceReview.preview.results.filter(row => row.requires_review || row.vehicles.length > 0 || row.overtime.length > 0).map(row => [row.person_id, row]));
            saveBulkAttendance.mutate({
              ...absenceReview.submission,
              entries: absenceReview.submission.entries.map(entry => {
                const review = reviews.get(entry.person_id);
                return review ? { ...entry,
                  ...(review.kind === 'ABSENCE' ? { remove_linked_work_token: review.token } : { salary_review_token: review.token }),
                  ...(choices[entry.person_id] ? { salary_credit_choice: choices[entry.person_id] } : {}) } : entry;
              }),
            });
          }}
        />
      )}
      {deleteTarget && (
        <div
          className="fixed inset-0 z-50 flex items-center justify-center bg-black/50 p-4"
          role="dialog"
          aria-modal="true"
          aria-labelledby="delete-worker-title"
          onClick={e => { if (e.target === e.currentTarget && !deletePerson.isPending) setDeleteTarget(null); }}
        >
          <section className="w-full max-w-md rounded-2xl border border-gray-200 bg-white p-5 shadow-xl dark:border-zinc-800 dark:bg-zinc-950 space-y-4">
            <div className="space-y-1.5">
              <h3 id="delete-worker-title" className="text-base font-bold text-gray-950 dark:text-white">
                Delete {deleteTarget.name}?
              </h3>
              <p className="text-xs leading-relaxed text-gray-600 dark:text-zinc-400">
                If this worker has <strong>no</strong> attendance, overtime, vehicle work, status, wage-change, or payment history, the record will be <strong>permanently deleted</strong>.
              </p>
              <p className="text-xs leading-relaxed text-gray-600 dark:text-zinc-400">
                If any history exists, the worker will be <strong>safely deactivated</strong> instead so all salary and audit records are preserved.
              </p>
            </div>
            {deletePerson.isError && (
              <p role="alert" className="text-xs text-red-600">
                {deletePerson.error instanceof Error ? deletePerson.error.message : 'Could not delete worker.'}
              </p>
            )}
            <div className="flex justify-end gap-2 pt-1">
              <button
                type="button"
                disabled={deletePerson.isPending}
                onClick={() => { deletePerson.reset(); setDeleteTarget(null); }}
                className="rounded-lg border border-gray-300 px-3 py-2 text-xs font-semibold text-gray-700 hover:bg-gray-50 dark:border-zinc-700 dark:text-zinc-200 cursor-pointer"
              >
                Cancel
              </button>
              <button
                type="button"
                disabled={deletePerson.isPending}
                onClick={() => deletePerson.mutate(deleteTarget)}
                className="rounded-lg bg-red-600 px-3 py-2 text-xs font-bold text-white hover:bg-red-700 disabled:opacity-60 cursor-pointer"
              >
                {deletePerson.isPending ? 'Deleting...' : 'Confirm Delete'}
              </button>
            </div>
          </section>
        </div>
      )}
    </div>
  );
};
