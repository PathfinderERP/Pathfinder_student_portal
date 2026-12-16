import React, { useState, useEffect, useRef, useMemo, useCallback } from 'react';
import { FileSearch, Search, RefreshCw, Users, FileText, ChevronLeft, ChevronRight, Trash2, Unlock, CheckCircle, Filter, Layers, UploadCloud, X, AlertTriangle, Edit3, CheckSquare, Download, FileSpreadsheet, Calendar, Clock } from 'lucide-react';
import { useTheme } from '../../../context/ThemeContext';
import { useAuth } from '../../../context/AuthContext';
import { useNavigate } from 'react-router-dom';
import axios from 'axios';
import toast from 'react-hot-toast';
import * as XLSX from 'xlsx';
import TestStatusBadge from './components/TestStatusBadge';
import TestFilterToolbar from './components/TestFilterToolbar';
import useTestFilters from './hooks/useTestFilters';

const TestResponses = ({ isOMR = false }) => {
    const { isDarkMode } = useTheme();
    const { getApiUrl, token } = useAuth();
    const navigate = useNavigate();
    const [tests, setTests] = useState([]);
    const [masterSessions, setMasterSessions] = useState([]);
    const [masterTargetExams, setMasterTargetExams] = useState([]);
    const [masterClassLevels, setMasterClassLevels] = useState([]);
    const [masterCentres, setMasterCentres] = useState([]);

    const [currentPage, setCurrentPage] = useState(1);
    const [itemsPerPage, setItemsPerPage] = useState(10);
    const [totalCount, setTotalCount] = useState(0);
    const [totalPages, setTotalPages] = useState(1);
    const [isLoading, setIsLoading] = useState(true);
    const pageCacheRef = useRef({});
    const testsAbortRef = useRef(null);
    const submissionsAbortRef = useRef(null);
    const [isSyncing, setIsSyncing] = useState(false);
    const [successModal, setSuccessModal] = useState({ isOpen: false, message: '' });
    const [generatingId, setGeneratingId] = useState(null);
    const [uploadModal, setUploadModal] = useState({ isOpen: false, testId: null, testName: '' });
    const [uploadFile, setUploadFile] = useState(null);
    const [isUploading, setIsUploading] = useState(false);
    const [replaceExisting, setReplaceExisting] = useState(false);
    // Failed records state
    const [failedModal, setFailedModal] = useState({ isOpen: false, testId: null, testName: '' });
    const [failedRecords, setFailedRecords] = useState([]);
    const [isFetchingFailed, setIsFetchingFailed] = useState(false);
    const [editedEnrollments, setEditedEnrollments] = useState({}); // { recordId: correctedValue }
    const [selectedFailedRecords, setSelectedFailedRecords] = useState([]);
    const [isDeletingFailed, setIsDeletingFailed] = useState(false);
    const [isRetrying, setIsRetrying] = useState(false);
    const activeFetchKeysRef = useRef(new Set()); // Track in-flight requests

    const {
        searchTerm,
        setSearchTerm,
        debouncedSearchTerm,
        selectedSessions,
        setSelectedSessions,
        selectedTargetExams,
        setSelectedTargetExams,
        selectedClassLevels,
        setSelectedClassLevels,
        selectedCentres,
        setSelectedCentres,
        selectedCompletion,
        setSelectedCompletion,
        startDate,
        setStartDate,
        endDate,
        setEndDate,
        dateFilterType,
        setDateFilterType,
        applyDatePreset,
        formatDateDisplay,
        sessionOptions,
        targetExamOptions,
        classLevelOptions,
        centreOptions,
        completionOptions,
        filteredRecords: filteredTests,
        activeFiltersCount,
        handleClearAllFilters,
        buildQueryParams,
    } = useTestFilters({
        tests,
        masterSessions,
        masterTargetExams,
        masterClassLevels,
        masterCentres,
        isOMR,
        includeAllotmentStatus: false,
        serverPaginated: true,
    });

    // Export Modal & Data state
    const [exportModal, setExportModal] = useState({ isOpen: false, preselectedCentreCode: 'all' });
    const [exportCentreFilter, setExportCentreFilter] = useState('all');
    const [exportStatusFilter, setExportStatusFilter] = useState('all');
    const [isPreparingExport, setIsPreparingExport] = useState(false);

    const handleOpenExportModal = (centreCode = 'all') => {
        setExportCentreFilter(centreCode);
        setExportModal({ isOpen: true, preselectedCentreCode: centreCode });
    };

    const handlePerformExport = async () => {
        if (!selectedTest?.id) return;
        setIsPreparingExport(true);
        try {
            const apiUrl = getApiUrl();
            const res = await axios.get(`${apiUrl}/api/tests/${selectedTest.id}/submissions/?centre_code=${exportCentreFilter}`, {
                headers: { Authorization: `Bearer ${token}` }
            });
            let rawData = res.data.data || [];

            // Filter by Status
            if (exportStatusFilter === 'attempted') {
                rawData = rawData.filter(s => (s.status || '').toLowerCase() !== 'available');
            } else if (exportStatusFilter === 'in_progress') {
                rawData = rawData.filter(s => (s.status || '').toLowerCase() === 'in progress');
            } else if (exportStatusFilter === 'not_attempted') {
                rawData = rawData.filter(s => (s.status || '').toLowerCase() === 'available');
            }

            if (rawData.length === 0) {
                toast.error('No student records found matching the selected filter.');
                setIsPreparingExport(false);
                return;
            }

            // Generate Excel (.xlsx) file
            const wb = XLSX.utils.book_new();

            const formatRow = (s, index) => ({
                'S.No': index + 1,
                'Centre Name': s.centre_name || 'N/A',
                'Centre Code': s.centre_code || 'N/A',
                'Student Name': s.student_name,
                'Enrollment Number': s.enroll_number,
                'Username': s.username,
                'Email': s.email || 'N/A',
                'Section': s.section,
                'Status': s.status,
                'Score': s.score !== null && s.score !== undefined ? s.score : 'N/A',
                'Submitted At': s.submitted_at ? new Date(s.submitted_at).toLocaleString() : 'N/A'
            });

            // Sheet 1: All Data
            const allRows = rawData.map((s, idx) => formatRow(s, idx));
            const wsAll = XLSX.utils.json_to_sheet(allRows);
            XLSX.utils.book_append_sheet(wb, wsAll, 'All Student Data');

            // Group by Centre for Centre-wise Sheets
            const centreMap = {};
            rawData.forEach(s => {
                const cKey = s.centre_name || 'Other';
                if (!centreMap[cKey]) centreMap[cKey] = [];
                centreMap[cKey].push(s);
            });

            Object.keys(centreMap).forEach(cName => {
                const safeName = cName.replace(/[:\\/?*[\]]/g, '').substring(0, 30);
                const cRows = centreMap[cName].map((s, idx) => formatRow(s, idx));
                const wsCentre = XLSX.utils.json_to_sheet(cRows);
                XLSX.utils.book_append_sheet(wb, wsCentre, safeName);
            });

            XLSX.writeFile(wb, `${selectedTest.name.replace(/[^a-zA-Z0-9]/g, '_')}_Responses.xlsx`);
            toast.success('Responses Exported Successfully!');
            setExportModal({ isOpen: false, preselectedCentreCode: 'all' });
        } catch (err) {
            console.error('Export Error:', err);
            toast.error('Failed to export responses.');
        } finally {
            setIsPreparingExport(false);
        }
    };

    const handleExportCentreSummary = () => {
        if (!selectedTest || !centres || centres.length === 0) {
            toast.error('No centre data available to export.');
            return;
        }

        const rows = centres.map((centre, index) => ({
            'S.No': index + 1,
            'Centre Name': centre.centre_details?.name || 'N/A',
            'Centre Code': centre.centre_details?.code || 'N/A',
            'Attempted Students': centre.submission_count || 0,
        }));

        // Add Total row
        const totalAttempted = centres.reduce((sum, c) => sum + (c.submission_count || 0), 0);
        rows.push({
            'S.No': '',
            'Centre Name': 'TOTAL',
            'Centre Code': '',
            'Attempted Students': totalAttempted,
        });

        const wb = XLSX.utils.book_new();
        const ws = XLSX.utils.json_to_sheet(rows);
        XLSX.utils.book_append_sheet(wb, ws, 'Centre Summary');

        const safeTestName = (selectedTest.name || 'Test').replace(/[^a-zA-Z0-9]/g, '_');
        XLSX.writeFile(wb, `${safeTestName}_Centre_Wise_Students.xlsx`);
        toast.success('Centre-wise student count exported successfully!');
    };

    const fetchMasterDropdowns = useCallback(async () => {
        try {
            const apiUrl = getApiUrl();
            const authHeader = { headers: { Authorization: `Bearer ${token}` } };
            const [sessionsRes, targetExamsRes, classesRes, centresRes] = await Promise.all([
                axios.get(`${apiUrl}/api/master-data/sessions/`, authHeader).catch(() => ({ data: [] })),
                axios.get(`${apiUrl}/api/master-data/target-exams/`, authHeader).catch(() => ({ data: [] })),
                axios.get(`${apiUrl}/api/master-data/classes/`, authHeader).catch(() => ({ data: [] })),
                axios.get(`${apiUrl}/api/centres/`, authHeader).catch(() => ({ data: [] })),
            ]);

            setMasterSessions(Array.isArray(sessionsRes.data) ? sessionsRes.data : (sessionsRes.data.results || []));
            setMasterTargetExams(Array.isArray(targetExamsRes.data) ? targetExamsRes.data : (targetExamsRes.data.results || []));
            setMasterClassLevels(Array.isArray(classesRes.data) ? classesRes.data : (classesRes.data.results || []));
            setMasterCentres(Array.isArray(centresRes.data) ? centresRes.data : (centresRes.data.results || []));
        } catch (err) {
            console.error('Failed to fetch master dropdowns:', err);
        }
    }, [getApiUrl, token]);

    const fetchTests = useCallback(async (forceRefresh = false, silent = false) => {
        const params = buildQueryParams(currentPage, itemsPerPage, forceRefresh ? { refresh: 'true' } : {});
        const cacheKey = params.toString();

        if (forceRefresh) {
            pageCacheRef.current = {};
            setIsSyncing(true);
        } else if (pageCacheRef.current[cacheKey]) {
            const cached = pageCacheRef.current[cacheKey];
            setTests(cached.results);
            setTotalCount(cached.count);
            setTotalPages(cached.totalPages);
            setIsLoading(false);
            return;
        } else {
            setIsLoading(true);
        }

        if (testsAbortRef.current) {
            testsAbortRef.current.abort();
        }
        const controller = new AbortController();
        testsAbortRef.current = controller;

        try {
            const apiUrl = getApiUrl();
            const res = await axios.get(`${apiUrl}/api/tests/?${cacheKey}`, {
                headers: { Authorization: `Bearer ${token}` },
                signal: controller.signal,
            });

            const payload = res.data;
            const list = Array.isArray(payload) ? payload : (payload.results || []);
            const count = Array.isArray(payload) ? payload.length : (payload.count ?? list.length);
            const pages = Array.isArray(payload) ? Math.max(1, Math.ceil(list.length / itemsPerPage)) : (payload.total_pages ?? Math.max(1, Math.ceil(count / itemsPerPage)));

            if (!forceRefresh) {
                pageCacheRef.current[cacheKey] = { results: list, count, totalPages: pages };
            } else {
                const cleanParams = buildQueryParams(currentPage, itemsPerPage);
                pageCacheRef.current[cleanParams.toString()] = { results: list, count, totalPages: pages };
            }

            setTests(list);
            setTotalCount(count);
            setTotalPages(pages);

            if (forceRefresh && !silent) toast.success('ERP Data Synchronized Successfully!');
        } catch (err) {
            if (axios.isCancel?.(err) || err.name === 'CanceledError' || err.code === 'ERR_CANCELED') return;
            console.error('Error fetching tests:', err);
            if (forceRefresh && !silent) toast.error('Failed to sync with ERP');
        } finally {
            setIsLoading(false);
            setIsSyncing(false);
        }
    }, [buildQueryParams, currentPage, itemsPerPage, getApiUrl, token]);

    useEffect(() => {
        fetchMasterDropdowns();
    }, [fetchMasterDropdowns]);

    useEffect(() => {
        fetchTests();
    }, [fetchTests]);

    useEffect(() => {
        const handleTestsUpdated = () => {
            pageCacheRef.current = {};
            fetchTests(true, true);
        };
        if (typeof window !== 'undefined') {
            window.addEventListener('tests-updated', handleTestsUpdated);
        }
        return () => {
            if (typeof window !== 'undefined') {
                window.removeEventListener('tests-updated', handleTestsUpdated);
            }
            testsAbortRef.current?.abort();
            submissionsAbortRef.current?.abort();
        };
    }, [fetchTests]);

    // Reset page on filter or page size change
    useEffect(() => {
        setCurrentPage(1);
    }, [debouncedSearchTerm, selectedSessions, selectedTargetExams, selectedClassLevels, selectedCentres, selectedCompletion, startDate, endDate, dateFilterType, itemsPerPage]);

    const pageCount = Math.max(1, totalPages);
    const currentTests = tests;

    // Drag to Scroll Logic
    const tableContainerRef = useRef(null);
    const [isDragging, setIsDragging] = useState(false);
    const [startX, setStartX] = useState(0);
    const [scrollLeft, setScrollLeft] = useState(0);

    const handleMouseDown = (e) => {
        setIsDragging(true);
        setStartX(e.pageX - tableContainerRef.current.offsetLeft);
        setScrollLeft(tableContainerRef.current.scrollLeft);
    };

    const handleMouseLeave = () => {
        setIsDragging(false);
    };

    const handleMouseUp = () => {
        setIsDragging(false);
    };

    const handleMouseMove = (e) => {
        if (!isDragging) return;
        e.preventDefault();
        const x = e.pageX - tableContainerRef.current.offsetLeft;
        const walk = (x - startX) * 2;
        tableContainerRef.current.scrollLeft = scrollLeft - walk;
    };

    const [viewMode, setViewMode] = useState('TESTS'); // 'TESTS', 'CENTRES', 'STUDENTS'
    const [selectedTest, setSelectedTest] = useState(null);
    const [selectedCentre, setSelectedCentre] = useState(null);
    const [centres, setCentres] = useState([]);
    const [submissions, setSubmissions] = useState([]);
    const [isCentresLoading, setIsCentresLoading] = useState(false);
    const [isSubmissionsLoading, setIsSubmissionsLoading] = useState(false);
    const [allottedSections, setAllottedSections] = useState([]);

    // Student search & filter (server-side paginated)
    const [studentSearch, setStudentSearch] = useState('');
    const [debouncedStudentSearch, setDebouncedStudentSearch] = useState('');
    const [studentFilter, setStudentFilter] = useState('all'); // 'all', 'attempted', 'not_attempted', 'in_progress'
    const [studentCurrentPage, setStudentCurrentPage] = useState(1);
    const [studentTotalCount, setStudentTotalCount] = useState(0);
    const [studentTotalPages, setStudentTotalPages] = useState(1);
    const [studentAttemptedCount, setStudentAttemptedCount] = useState(0);
    const [studentTotalAll, setStudentTotalAll] = useState(0);
    const studentItemsPerPage = 50;

    useEffect(() => {
        const timer = setTimeout(() => {
            setDebouncedStudentSearch(studentSearch.trim());
        }, 350);
        return () => clearTimeout(timer);
    }, [studentSearch]);

    const handleViewCentres = async (test) => {
        const fetchKey = `centres-${test.id}`;
        if (activeFetchKeysRef.current.has(fetchKey)) return;

        setSelectedTest(test);
        setViewMode('CENTRES');
        setIsCentresLoading(true);
        activeFetchKeysRef.current.add(fetchKey);
        try {
            const apiUrl = getApiUrl();
            const res = await axios.get(`${apiUrl}/api/tests/${test.id}/centres/`, {
                headers: { Authorization: `Bearer ${token}` }
            });
            setCentres(res.data);
        } catch (err) {
            console.error('Error fetching centres:', err);
        } finally {
            setIsCentresLoading(false);
            activeFetchKeysRef.current.delete(fetchKey);
        }
    };

    const fetchSubmissionsPage = useCallback(async (centre, pageNum, statusFilter, searchVal, forceRefresh = false) => {
        if (!selectedTest?.id || !centre?.centre_details?.code) return;

        if (submissionsAbortRef.current) {
            submissionsAbortRef.current.abort();
        }
        const controller = new AbortController();
        submissionsAbortRef.current = controller;

        setIsSubmissionsLoading(true);
        try {
            const apiUrl = getApiUrl();
            const params = new URLSearchParams({
                centre_code: centre.centre_details.code,
                page: String(pageNum),
                page_size: String(studentItemsPerPage),
            });
            if (statusFilter && statusFilter !== 'all') {
                params.set('status', statusFilter);
            }
            if (searchVal) {
                params.set('search', searchVal);
            }
            if (forceRefresh) {
                params.set('refresh', 'true');
            }
            const res = await axios.get(`${apiUrl}/api/tests/${selectedTest.id}/submissions/?${params.toString()}`, {
                headers: { Authorization: `Bearer ${token}` },
                signal: controller.signal,
            });
            const data = res.data || {};
            const rows = data.data || [];
            setSubmissions(rows);
            setAllottedSections(data.allotted_sections || []);
            setStudentTotalCount(data.count ?? rows.length);
            setStudentTotalPages(data.total_pages ?? Math.max(1, Math.ceil((data.count ?? rows.length) / studentItemsPerPage)));
            setStudentAttemptedCount(data.attempted_count ?? 0);
            setStudentTotalAll(data.total_all ?? (data.count ?? rows.length));
        } catch (err) {
            if (axios.isCancel?.(err) || err.name === 'CanceledError' || err.code === 'ERR_CANCELED') return;
            console.error('Error fetching submissions:', err);
            toast.error('Failed to sync ERP data');
        } finally {
            setIsSubmissionsLoading(false);
        }
    }, [selectedTest?.id, studentItemsPerPage, getApiUrl, token]);

    const handleViewSubmissions = (centre, forceRefresh = false) => {
        if (forceRefresh) {
            fetchSubmissionsPage(centre, studentCurrentPage, studentFilter, debouncedStudentSearch, true);
            return;
        }
        setSubmissions([]); // Clear previous to prevent flickering
        setSelectedCentre(centre);
        setViewMode('STUDENTS');
        setStudentSearch('');
        setDebouncedStudentSearch('');
        setStudentFilter('all');
        setStudentCurrentPage(1);
        setStudentTotalCount(0);
        setStudentTotalPages(1);
        setStudentAttemptedCount(0);
        setStudentTotalAll(0);
    };

    useEffect(() => {
        if (viewMode === 'STUDENTS' && selectedTest?.id && selectedCentre?.centre_details?.code) {
            fetchSubmissionsPage(selectedCentre, studentCurrentPage, studentFilter, debouncedStudentSearch, false);
        }
    }, [viewMode, selectedTest?.id, selectedCentre?.centre_details?.code, studentCurrentPage, studentFilter, debouncedStudentSearch, fetchSubmissionsPage]);

    // Robust helper for status checks
    const getNormalizedStatus = (s) => (s || '').toString().trim().toLowerCase();

    // Reset student page on filter change
    useEffect(() => {
        setStudentCurrentPage(1);
    }, [debouncedStudentSearch, studentFilter]);

    const studentPageCount = Math.max(1, studentTotalPages);
    const currentSubmissions = submissions;

    const attemptedCountSummary = studentAttemptedCount;
    const showingCountSummary = studentTotalCount;

    const handleUploadExcel = async () => {
        if (!uploadFile || !uploadModal.testId) {
            toast.error('Please select a file first.');
            return;
        }

        setIsUploading(true);
        const formData = new FormData();
        formData.append('file', uploadFile);
        formData.append('replace_existing', replaceExisting);

        try {
            const apiUrl = getApiUrl();
            const res = await axios.post(`${apiUrl}/api/tests/${uploadModal.testId}/upload_omr_excel/`, formData, {
                headers: { 
                    Authorization: `Bearer ${token}`,
                    'Content-Type': 'multipart/form-data'
                }
            });
            const { success_count = 0, failed_count = 0, message } = res.data;
            toast.success(message || `Uploaded ${success_count} student(s) successfully.`);
            if (failed_count > 0) {
                toast(`⚠️ ${failed_count} enrollment(s) could not be matched. Click the amber 'Failed' button to resolve them.`, { icon: '⚠️', duration: 6000 });
            }
            setUploadModal({ isOpen: false, testId: null, testName: '' });
            setUploadFile(null);
            setReplaceExisting(false);
            fetchTests(true, true); // refresh and sync to update counts
        } catch (err) {
            console.error('Error uploading Excel:', err);
            toast.error(err.response?.data?.error || 'Failed to upload Excel file.');
        } finally {
            setIsUploading(false);
        }
    };

    const handleOpenFailedModal = async (test) => {
        setFailedModal({ isOpen: true, testId: test.id, testName: test.name });
        setFailedRecords([]);
        setEditedEnrollments({});
        setIsFetchingFailed(true);
        try {
            const apiUrl = getApiUrl();
            const res = await axios.get(`${apiUrl}/api/tests/${test.id}/failed_omr_records/`, {
                headers: { Authorization: `Bearer ${token}` }
            });
            setFailedRecords(res.data || []);
            // Pre-fill edits with current values
            const initEdits = {};
            (res.data || []).forEach(r => { initEdits[r.id] = r.original_enrollment; });
            setEditedEnrollments(initEdits);
        } catch (err) {
            toast.error('Failed to load failed records.');
        } finally {
            setIsFetchingFailed(false);
            setSelectedFailedRecords([]); // Reset selections on load
        }
    };

    const handleDeleteFailed = async () => {
        if (!failedModal.testId || selectedFailedRecords.length === 0) return;
        setIsDeletingFailed(true);
        try {
            const apiUrl = getApiUrl();
            const res = await axios.post(
                `${apiUrl}/api/tests/${failedModal.testId}/delete_failed_omr/`,
                { ids: selectedFailedRecords },
                { headers: { Authorization: `Bearer ${token}` } }
            );
            toast.success(res.data.message || 'Records deleted successfully.');
            setFailedRecords(prev => prev.filter(r => !selectedFailedRecords.includes(r.id)));
            setSelectedFailedRecords([]);
            fetchTests(true, true); // auto sync silently
            
            if (failedRecords.length === selectedFailedRecords.length) {
                 setFailedModal({ isOpen: false, testId: null, testName: '' });
            }
        } catch (err) {
            toast.error(err.response?.data?.error || 'Failed to delete records.');
        } finally {
            setIsDeletingFailed(false);
        }
    };

    const handleRetryFailed = async () => {
        if (!failedModal.testId || failedRecords.length === 0) return;
        setIsRetrying(true);
        const corrections = failedRecords.map(r => ({
            id: r.id,
            corrected_enrollment: editedEnrollments[r.id] || r.original_enrollment
        }));
        try {
            const apiUrl = getApiUrl();
            const res = await axios.post(
                `${apiUrl}/api/tests/${failedModal.testId}/retry_failed_omr/`,
                corrections,
                { headers: { Authorization: `Bearer ${token}` } }
            );
            const { resolved_count = 0, still_failed = [] } = res.data;
            if (resolved_count > 0) toast.success(`✅ ${resolved_count} enrollment(s) resolved successfully!`);
            if (still_failed.length > 0) toast.error(`${still_failed.length} enrollment(s) still could not be matched.`);
            if (still_failed.length === 0) {
                setFailedModal({ isOpen: false, testId: null, testName: '' });
            } else {
                setFailedRecords(still_failed);
                const newEdits = {};
                still_failed.forEach(r => { newEdits[r.id] = r.original_enrollment; });
                setEditedEnrollments(newEdits);
            }
            fetchTests(true, true); // auto sync silently
        } catch (err) {
            toast.error(err.response?.data?.error || 'Retry failed.');
        } finally {
            setIsRetrying(false);
        }
    };

    const handleGenerateResult = async (testId) => {
        setGeneratingId(testId);
        try {
            const apiUrl = getApiUrl();
            const res = await axios.post(`${apiUrl}/api/tests/${testId}/generate_result/`, {}, {
                headers: { Authorization: `Bearer ${token}` }
            });
            setSuccessModal({
                isOpen: true,
                message: res.data.message || 'The exam results have been successfully processed and synchronized.'
            });
            fetchTests(true, true); // auto sync silently
        } catch (err) {
            console.error('Error generating results:', err);
            toast.error(err.response?.data?.error || 'Failed to generate results. Ensure exam is over for all centres.');
        } finally {
            setGeneratingId(null);
        }
    };

    const [isModalLoading, setIsModalLoading] = useState(false);
    const [confirmModal, setConfirmModal] = useState({ isOpen: false, title: '', message: '', onConfirm: null, type: 'blue' });

    const handleResetSession = (studentId, studentName) => {
        setConfirmModal({
            isOpen: true,
            title: 'Reset Session',
            message: `Are you sure you want to completely RESET the session for ${studentName.toUpperCase()}? All current progress will be destroyed and the student can give a fresh exam.`,
            type: 'red',
            onConfirm: async () => {
                setIsModalLoading(true);
                try {
                    const apiUrl = getApiUrl();
                    const res = await axios.post(`${apiUrl}/api/tests/${selectedTest.id}/reset_test/`,
                        { student_id: studentId },
                        { headers: { Authorization: `Bearer ${token}` } }
                    );
                    toast.success(res.data.message || 'Session reset successfully.');
                    handleViewSubmissions(selectedCentre, true);
                } catch (err) {
                    console.error('Error resetting:', err);
                    toast.error('Failed to reset session');
                } finally {
                    setIsModalLoading(false);
                    setConfirmModal(prev => ({ ...prev, isOpen: false }));
                }
            }
        });
    };

    const handleResumeSession = (studentId, studentName) => {
        setConfirmModal({
            isOpen: true,
            title: 'Unlock Session',
            message: `Allow ${studentName.toUpperCase()} to resume their recorded exam session? This will unlock the test for exactly ONE entry.`,
            type: 'blue',
            onConfirm: async () => {
                setIsModalLoading(true);
                try {
                    const apiUrl = getApiUrl();
                    const res = await axios.post(`${apiUrl}/api/tests/${selectedTest.id}/resume_test/`,
                        { student_id: studentId },
                        { headers: { Authorization: `Bearer ${token}` } }
                    );
                    toast.success(res.data.message || 'Session unlocked successfully.');
                    handleViewSubmissions(selectedCentre, true);
                } catch (err) {
                    console.error('Error unlocking:', err);
                    toast.error('Failed to unlock session');
                } finally {
                    setIsModalLoading(false);
                    setConfirmModal(prev => ({ ...prev, isOpen: false }));
                }
            }
        });
    };

    // Helper Component for Confirmation
    const ConfirmationModal = () => {
        if (!confirmModal.isOpen) return null;

        return (
            <div className="fixed inset-0 z-9999 flex items-center justify-center p-6 backdrop-blur-sm bg-black/40 animate-in fade-in duration-300">
                <div className={`w-full max-w-md rounded-[5px] shadow-2xl overflow-hidden border ${isDarkMode ? 'bg-[#0F131A] border-white/5 shadow-black/60' : 'bg-white border-slate-200 shadow-slate-300/50'}`}>
                    <div className="relative h-1.5 w-full bg-slate-100/10 overflow-hidden">
                        <div className={`absolute inset-0 h-full transition-all duration-300 ${confirmModal.type === 'red' ? 'bg-red-500' : 'bg-blue-500'} ${isModalLoading ? 'animate-pulse w-[40%]' : 'w-full'}`} />
                    </div>
                    <div className="p-8">
                        <div className="flex items-center gap-4 mb-6">
                            <div className={`p-3 rounded-full ${confirmModal.type === 'red' ? 'bg-red-500/10 text-red-500' : 'bg-blue-500/10 text-blue-500'}`}>
                                {confirmModal.type === 'red' ? <Trash2 size={24} /> : <Unlock size={24} />}
                            </div>
                            <h2 className={`text-xl font-black uppercase tracking-tight ${isDarkMode ? 'text-white' : 'text-slate-800'}`}>
                                {confirmModal.title}
                            </h2>
                        </div>
                        <p className={`text-sm font-bold leading-relaxed mb-8 opacity-60 ${isDarkMode ? 'text-slate-400' : 'text-slate-600'}`}>
                            {confirmModal.message}
                        </p>
                        <div className="flex flex-col sm:flex-row gap-3">
                            <button
                                onClick={() => !isModalLoading && setConfirmModal(prev => ({ ...prev, isOpen: false }))}
                                disabled={isModalLoading}
                                className={`flex-1 py-4 rounded-[5px] text-[10px] font-black uppercase tracking-widest border transition-all active:scale-95 ${isDarkMode ? 'bg-white/5 border-white/10 text-slate-400 hover:text-white' : 'bg-slate-50 border-slate-200 text-slate-500 hover:bg-slate-100'} ${isModalLoading ? 'opacity-50 cursor-not-allowed' : ''}`}
                            >
                                Cancel
                            </button>
                            <button
                                onClick={confirmModal.onConfirm}
                                disabled={isModalLoading}
                                className={`flex-1 py-4 rounded-[5px] text-[10px] font-black uppercase tracking-widest text-white transition-all active:scale-95 shadow-lg flex items-center justify-center gap-2
                                ${confirmModal.type === 'red' ? 'bg-red-500 hover:bg-red-600 shadow-red-500/30' : 'bg-blue-500 hover:bg-blue-600 shadow-blue-500/30'}
                                ${isModalLoading ? 'opacity-80 cursor-not-allowed' : ''}`}
                            >
                                {isModalLoading ? <RefreshCw size={14} className="animate-spin" /> : null}
                                {isModalLoading ? 'Processing...' : 'Confirm Action'}
                            </button>
                        </div>
                    </div>
                </div>
            </div>
        );
    };

    // Success Notification Modal
    const SuccessModal = () => {
        if (!successModal.isOpen) return null;

        return (
            <div className="fixed inset-0 z-10000 flex items-center justify-center p-6 backdrop-blur-xl bg-black/60 animate-in fade-in zoom-in duration-500">
                <div className={`w-full max-w-sm rounded-[5px] shadow-2xl overflow-hidden border ${isDarkMode ? 'bg-[#0F131A] border-white/5 shadow-black/80' : 'bg-white border-slate-200 shadow-slate-300/50'}`}>
                    <div className="p-10 flex flex-col items-center text-center">
                        <div className="mb-6 relative">
                            <div className="absolute inset-0 bg-emerald-500/20 blur-[50px] rounded-full animate-pulse"></div>
                            <div className={`relative p-6 rounded-full bg-emerald-500/10 text-emerald-500 border border-emerald-500/20 shadow-inner group overflow-hidden`}>
                                <div className="absolute inset-0 translate-y-full bg-emerald-500/10 group-hover:translate-y-0 transition-transform duration-500"></div>
                                <CheckCircle size={56} strokeWidth={2.5} className="relative z-10 animate-in slide-in-from-bottom-4 duration-700" />
                            </div>
                        </div>

                        <h2 className={`text-3xl font-black uppercase tracking-tight mb-3 ${isDarkMode ? 'text-white' : 'text-slate-800'}`}>
                            Complete<span className="text-emerald-500">_</span>
                        </h2>

                        <p className={`text-sm font-bold leading-relaxed mb-10 opacity-60 px-2 ${isDarkMode ? 'text-slate-400' : 'text-slate-600'}`}>
                            {successModal.message}
                        </p>

                        <button
                            onClick={() => setSuccessModal({ isOpen: false, message: '' })}
                            className="w-full py-5 rounded-[5px] bg-linear-to-br from-emerald-500 to-emerald-600 hover:from-emerald-400 hover:to-emerald-500 text-white text-[11px] font-black uppercase tracking-[0.25em] transition-all hover:scale-[1.02] active:scale-95 shadow-xl shadow-emerald-500/30 flex items-center justify-center gap-3"
                        >
                            Continue Deployment
                        </button>
                    </div>
                </div>
            </div>
        );
    };

    // --- Page Views ---

    // Handle loading state
    if (isLoading && viewMode === 'TESTS') {
        return <div className="flex items-center justify-center min-h-screen"><RefreshCw className="animate-spin text-blue-500" size={48} /></div>;
    }

    return (
        <div className={`p-6 min-h-screen ${isDarkMode ? 'bg-slate-900 text-white' : 'bg-slate-50 text-slate-900'}`}>
            {viewMode === 'TESTS' && (
                <div className="animate-in fade-in slide-in-from-bottom-4 duration-700">
                    {/* Main Test List Header & Filters */}
                    <TestFilterToolbar
                        searchTerm={searchTerm}
                        setSearchTerm={setSearchTerm}
                        startDate={startDate}
                        setStartDate={setStartDate}
                        endDate={endDate}
                        setEndDate={setEndDate}
                        dateFilterType={dateFilterType}
                        setDateFilterType={setDateFilterType}
                        applyDatePreset={applyDatePreset}
                        formatDateDisplay={formatDateDisplay}
                        showDateFilter={true}
                        sessionOptions={sessionOptions}
                        selectedSessions={selectedSessions}
                        setSelectedSessions={setSelectedSessions}
                        targetExamOptions={targetExamOptions}
                        selectedTargetExams={selectedTargetExams}
                        setSelectedTargetExams={setSelectedTargetExams}
                        classLevelOptions={classLevelOptions}
                        selectedClassLevels={selectedClassLevels}
                        setSelectedClassLevels={setSelectedClassLevels}
                        centreOptions={centreOptions}
                        selectedCentres={selectedCentres}
                        setSelectedCentres={setSelectedCentres}
                        completionOptions={completionOptions}
                        selectedCompletion={selectedCompletion}
                        setSelectedCompletion={setSelectedCompletion}
                        activeFiltersCount={activeFiltersCount}
                        onClearAll={handleClearAllFilters}
                        totalCount={totalCount}
                        filteredCount={totalCount}
                        isDarkMode={isDarkMode}
                        headerTitle="Test Response Analysis"
                        headerSubtitle="Track student participation and responses across centres"
                        customActions={
                            <div className="flex items-center gap-2">
                                <button
                                    onClick={() => fetchTests(false)}
                                    title="Manual Refresh"
                                    className={`p-2.5 rounded-[5px] border transition-all hover:scale-105 active:rotate-180 text-xs font-bold flex items-center gap-1.5 ${isDarkMode ? 'bg-[#10141D] border-white/10 text-slate-400 hover:text-white' : 'bg-white border-slate-200 text-slate-600 hover:text-slate-900 shadow-sm'}`}
                                >
                                    <RefreshCw size={14} className={isLoading && !isSyncing ? 'animate-spin text-orange-500' : ''} />
                                    <span className="hidden sm:inline">Refresh</span>
                                </button>
                                <button
                                    onClick={() => fetchTests(true)}
                                    disabled={isSyncing}
                                    className={`px-4 py-2.5 rounded-[5px] bg-orange-600 hover:bg-orange-700 text-white font-black text-[10px] uppercase tracking-widest flex items-center gap-2 transition-all shadow-lg shadow-orange-500/20 active:scale-95 ${isSyncing ? 'opacity-70 pointer-events-none' : ''}`}
                                >
                                    <RefreshCw size={14} className={isSyncing ? 'animate-spin' : ''} />
                                    {isSyncing ? 'Syncing...' : 'SYNC WITH ERP'}
                                </button>
                            </div>
                        }
                    />

                    {/* Table */}
                    <div className={`rounded-[5px] border overflow-hidden shadow-2xl ${isDarkMode ? 'bg-[#10141D] border-white/5 shadow-black/40' : 'bg-white border-slate-100 shadow-slate-200/50'}`}>
                        <div
                            ref={tableContainerRef}
                            onMouseDown={handleMouseDown}
                            onMouseLeave={handleMouseLeave}
                            onMouseUp={handleMouseUp}
                            onMouseMove={handleMouseMove}
                            className={`overflow-x-auto ${isDragging ? 'cursor-grabbing select-none' : 'cursor-grab'}`}
                        >
                            <table className="w-full text-left">
                                <thead>
                                    <tr className={`text-[10px] font-black uppercase tracking-widest border-b ${isDarkMode ? 'bg-white/5 text-slate-500 border-white/5' : 'bg-slate-50 text-slate-400 border-slate-100'}`}>
                                        <th className="py-5 px-6">#</th>
                                        <th className="py-5 px-6">Test Name</th>
                                        <th className="py-5 px-6">Test Code</th>
                                        <th className="py-5 px-6 text-center">Attempts</th>
                                        <th className="py-5 px-6 text-center">Centres</th>
                                        {isOMR && <th className="py-5 px-6 text-center">Failed Records</th>}
                                        <th className="py-5 px-6 text-center">Results</th>
                                    </tr>
                                </thead>
                                <tbody className={`divide-y ${isDarkMode ? 'divide-white/5' : 'divide-slate-50'}`}>
                                    {isLoading ? (
                                        Array(5).fill(0).map((_, i) => (
                                            <tr key={i} className="animate-pulse">
                                                <td colSpan={isOMR ? 7 : 6} className="py-8 px-6">
                                                    <div className={`h-4 rounded-full ${isDarkMode ? 'bg-white/5' : 'bg-slate-100'}`} />
                                                </td>
                                            </tr>
                                        ))
                                    ) : currentTests.length === 0 ? (
                                        <tr>
                                            <td colSpan={isOMR ? 7 : 6} className="py-20 text-center">
                                                <div className="opacity-20 flex flex-col items-center gap-3">
                                                    <FileSearch size={48} />
                                                    <p className="text-sm font-black uppercase tracking-[0.2em]">No Tests Found</p>
                                                </div>
                                            </td>
                                        </tr>
                                    ) : currentTests.map((test, index) => (
                                        <tr key={test.id} className={`group transition-all ${isDarkMode ? 'hover:bg-white/2' : 'hover:bg-blue-50/30'}`}>
                                            <td className="py-5 px-6 text-xs font-black opacity-30">{(currentPage - 1) * itemsPerPage + index + 1}</td>
                                            <td className="py-5 px-6">
                                                <div className="flex flex-col">
                                                    <div className="flex items-center gap-2 mb-1 flex-wrap">
                                                        <span className="text-xs font-black uppercase tracking-tight">{test.name}</span>
                                                        <TestStatusBadge test={test} />
                                                    </div>
                                                    <span className="text-[9px] font-bold opacity-40 uppercase tracking-wider">
                                                        {Array.isArray(test.sessions_details) && test.sessions_details.length > 0 ? (test.sessions_details.length > 3 ? `${test.sessions_details.slice(0, 3).map(s => s.name).join(', ')} + ${test.sessions_details.length - 3} session` : test.sessions_details.map(s => s.name).join(', ')) : (test.session_details?.name || '-')} • {Array.isArray(test.class_levels_details) && test.class_levels_details.length > 0 ? test.class_levels_details.map(c => c.name).join(', ') : (test.class_level_details?.name || '-')} • {Array.isArray(test.target_exam_details) ? (test.target_exam_details.length > 3 ? `${test.target_exam_details.slice(0, 3).map(te => te.name).join(', ')} + ${test.target_exam_details.length - 3} test` : test.target_exam_details.map(te => te.name).join(', ')) : (test.target_exam_details?.name || '-')}
                                                    </span>
                                                    {(test.start_time || test.created_at) && (
                                                        <div className="flex items-center gap-2 mt-1 flex-wrap">
                                                            {test.start_time ? (
                                                                <span className="inline-flex items-center gap-1 text-[9px] font-bold text-blue-500 dark:text-blue-400" title={`Schedule: ${formatDateDisplay(test.start_time)} to ${formatDateDisplay(test.end_time)}`}>
                                                                    <Calendar size={10} />
                                                                    <span>
                                                                        {formatDateDisplay(test.start_time)}
                                                                        {test.end_time && ` — ${formatDateDisplay(test.end_time)}`}
                                                                    </span>
                                                                </span>
                                                            ) : test.created_at ? (
                                                                <span className="inline-flex items-center gap-1 text-[9px] font-medium text-slate-400 dark:text-slate-500" title={`Created: ${formatDateDisplay(test.created_at)}`}>
                                                                    <Clock size={10} />
                                                                    <span>Created {formatDateDisplay(test.created_at, true)}</span>
                                                                </span>
                                                            ) : null}
                                                        </div>
                                                    )}
                                                </div>
                                            </td>
                                            <td className="py-5 px-6">
                                                <span className="px-3 py-1.5 bg-purple-500/10 text-purple-500 rounded-[5px] text-xs font-bold font-mono tracking-widest border border-purple-500/20">
                                                    {test.code}
                                                </span>
                                            </td>
                                            <td className="py-5 px-6 text-center">
                                                <div className="flex items-center justify-center gap-2">
                                                    <Users size={14} className="text-orange-500" />
                                                    <span className="text-sm font-black">{test.total_students || 0}</span>
                                                </div>
                                            </td>

                                            <td className="py-5 px-6 text-center">
                                                <button
                                                    onClick={() => handleViewCentres(test)}
                                                    className="px-4 py-1.5 bg-blue-500 hover:bg-blue-600 text-white rounded-[5px] text-[9px] font-black uppercase tracking-widest transition-all shadow-lg shadow-blue-500/20 active:scale-95"
                                                >
                                                    View Centres
                                                </button>
                                            </td>
                                            {/* Failed Records column — only for OMR tests */}
                                            {isOMR && (
                                                <td className="py-5 px-6 text-center">
                                                    <button
                                                        onClick={() => handleOpenFailedModal(test)}
                                                        disabled={!test.failed_omr_count || test.failed_omr_count === 0}
                                                        title={test.failed_omr_count > 0
                                                            ? `${test.failed_omr_count} unmatched enrollment(s) — click to fix`
                                                            : 'No failed records'}
                                                        className={`px-4 py-1.5 rounded-[5px] text-[9px] font-black uppercase tracking-widest transition-all active:scale-95 flex items-center justify-center gap-1.5 mx-auto
                                                            ${test.failed_omr_count > 0
                                                                ? 'bg-amber-500 hover:bg-amber-600 text-white shadow-lg shadow-amber-500/20 cursor-pointer'
                                                                : 'bg-slate-200 text-slate-400 cursor-not-allowed opacity-40 shadow-none'}`}
                                                    >
                                                        <AlertTriangle size={11} />
                                                        {test.failed_omr_count > 0 ? `${test.failed_omr_count} Failed` : 'No Failures'}
                                                    </button>
                                                </td>
                                            )}
                                            <td className="py-5 px-6 text-center">
                                                <div className="flex flex-col gap-2 justify-center">
                                                    {isOMR && (
                                                        <button
                                                            onClick={() => setUploadModal({ isOpen: true, testId: test.id, testName: test.name })}
                                                            className={`px-4 py-1.5 rounded-[5px] text-[9px] font-black uppercase tracking-widest transition-all active:scale-95 flex items-center justify-center gap-1.5 w-full bg-blue-500 hover:bg-blue-600 text-white shadow-lg shadow-blue-500/20`}
                                                        >
                                                            <UploadCloud size={11} />
                                                            Upload Excel
                                                        </button>
                                                    )}
                                                    <button
                                                    onClick={() => handleGenerateResult(test.id)}
                                                    disabled={isOMR ? (!test.is_completed || generatingId === test.id || !test.total_students) : ((!test.is_over && !test.is_completed) || generatingId === test.id)}
                                                    title={isOMR 
                                                        ? (!test.is_completed 
                                                            ? "Turn on Completed toggle in Test Management first." 
                                                            : (!test.total_students 
                                                                ? "Please upload OMR Excel sheet first." 
                                                                : "Click to generate result")) 
                                                        : ((!test.is_over && !test.is_completed) 
                                                            ? "Exam is still in progress. Can only generate after end time of all centres." 
                                                            : "Click to generate result")}
                                                    className={`px-4 py-1.5 rounded-[5px] text-[9px] font-black uppercase tracking-widest transition-all active:scale-95 flex items-center gap-1.5 mx-auto
                                                        ${(isOMR ? (test.is_completed && test.total_students > 0) : (test.is_over || test.is_completed))
                                                            ? (generatingId === test.id ? 'bg-green-500/50 text-white cursor-wait' : 'bg-green-500 hover:bg-green-600 text-white shadow-lg shadow-green-600/20')
                                                            : 'bg-slate-200 text-slate-400 cursor-not-allowed opacity-50 shadow-none'}
                                                     `}
                                                >
                                                    {generatingId === test.id ? <RefreshCw size={11} className="animate-spin" /> : <FileText size={11} />}
                                                    {generatingId === test.id ? 'Processing...' : (test.is_completed ? 'Regenerate' : 'Generate Result')}
                                                </button>
                                                </div>
                                            </td>
                                        </tr>
                                    ))}
                                </tbody>
                            </table>
                        </div>

                        {/* Pagination Footer */}
                        {filteredTests.length > 0 && (
                            <div className={`px-8 py-5 border-t flex flex-col sm:flex-row justify-between items-center gap-6 ${isDarkMode ? 'bg-white/5 border-white/5' : 'bg-slate-50/50 border-slate-100'}`}>
                                <div className="flex items-center gap-8">
                                    <div className="flex items-center gap-3">
                                        <span className={`text-[10px] font-black uppercase tracking-widest ${isDarkMode ? 'text-slate-500' : 'text-slate-400'}`}>Rows per page:</span>
                                        <select
                                            value={itemsPerPage}
                                            onChange={(e) => { setItemsPerPage(Number(e.target.value)); setCurrentPage(1); }}
                                            className={`bg-transparent text-xs font-black outline-none cursor-pointer ${isDarkMode ? 'text-white' : 'text-slate-900'}`}
                                        >
                                            {[5, 10, 20, 50].map(val => <option key={val} value={val} className={isDarkMode ? 'bg-[#0F131A]' : 'bg-white'}>{val}</option>)}
                                        </select>
                                    </div>
                                    <div className={`text-[10px] font-black uppercase tracking-widest ${isDarkMode ? 'text-slate-500' : 'text-slate-400'}`}>
                                        Showing <span className={isDarkMode ? 'text-white' : 'text-slate-900'}>{(currentPage - 1) * itemsPerPage + 1}</span> to <span className={isDarkMode ? 'text-white' : 'text-slate-900'}>{Math.min(currentPage * itemsPerPage, totalCount)}</span> of <span className={isDarkMode ? 'text-white' : 'text-slate-900'}>{totalCount}</span> results
                                    </div>
                                </div>

                                <div className="flex items-center gap-2">
                                    <button
                                        onClick={() => setCurrentPage(1)}
                                        disabled={currentPage === 1}
                                        className={`px-3 py-2 rounded-[5px] text-[10px] font-black uppercase transition-all ${currentPage === 1 ? 'opacity-30 cursor-not-allowed' : 'hover:bg-orange-500 hover:text-white'} ${isDarkMode ? 'bg-white/5' : 'bg-white border border-slate-200'}`}
                                    >
                                        First
                                    </button>
                                    <button
                                        onClick={() => setCurrentPage(p => Math.max(1, p - 1))}
                                        disabled={currentPage === 1}
                                        className={`p-2 rounded-[5px] transition-all ${currentPage === 1 ? 'opacity-30 cursor-not-allowed' : 'hover:bg-orange-500 hover:text-white'} ${isDarkMode ? 'bg-white/5' : 'bg-white border border-slate-200'}`}
                                    >
                                        <ChevronLeft size={16} />
                                    </button>

                                    <div className="flex items-center gap-1 mx-2">
                                        {Array.from({ length: Math.min(pageCount, 5) }, (_, i) => {
                                            let pageNum;
                                            if (pageCount <= 5) pageNum = i + 1;
                                            else if (currentPage <= 3) pageNum = i + 1;
                                            else if (currentPage >= pageCount - 2) pageNum = pageCount - 4 + i;
                                            else pageNum = currentPage - 2 + i;

                                            return (
                                                <button
                                                    key={pageNum}
                                                    onClick={() => setCurrentPage(pageNum)}
                                                    className={`w-8 h-8 rounded-[5px] text-xs font-black transition-all ${currentPage === pageNum ? 'bg-orange-500 text-white shadow-lg shadow-orange-500/30' : `hover:bg-orange-500/10 ${isDarkMode ? 'text-slate-400' : 'text-slate-500'}`}`}
                                                >
                                                    {pageNum}
                                                </button>
                                            );
                                        })}
                                    </div>

                                    <button
                                        onClick={() => setCurrentPage(p => Math.min(pageCount, p + 1))}
                                        disabled={currentPage === pageCount}
                                        className={`p-2 rounded-[5px] transition-all ${currentPage === pageCount ? 'opacity-30 cursor-not-allowed' : 'hover:bg-orange-500 hover:text-white'} ${isDarkMode ? 'bg-white/5' : 'bg-white border border-slate-200'}`}
                                    >
                                        <ChevronRight size={16} />
                                    </button>
                                    <button
                                        onClick={() => setCurrentPage(pageCount)}
                                        disabled={currentPage === pageCount}
                                        className={`px-3 py-2 rounded-[5px] text-[10px] font-black uppercase transition-all ${currentPage === pageCount ? 'opacity-30 cursor-not-allowed' : 'hover:bg-orange-500 hover:text-white'} ${isDarkMode ? 'bg-white/5' : 'bg-white border border-slate-200'}`}
                                    >
                                        Last
                                    </button>
                                </div>
                            </div>
                        )}

                    </div>
                </div>
            )}

            {viewMode === 'CENTRES' && (
                <div className="animate-in fade-in slide-in-from-right-4 duration-500">
                    {/* Centres Page Header */}
                    <div className={`p-8 rounded-[5px] border shadow-xl mb-8 ${isDarkMode ? 'bg-[#10141D] border-white/5' : 'bg-white border-slate-200 shadow-slate-200/50'}`}>
                        <div className="flex justify-between items-center">
                            <div className="flex items-center gap-4">
                                <button
                                    onClick={() => setViewMode('TESTS')}
                                    className={`p-2 rounded-[5px] border transition-all ${isDarkMode ? 'bg-white/5 border-white/10 text-slate-400 hover:text-white' : 'bg-white border-slate-200 text-slate-500 hover:bg-slate-50'}`}
                                >
                                    <ChevronLeft size={20} />
                                </button>
                                <div>
                                    <h2 className="text-2xl font-black tracking-tight uppercase">
                                        All <span className="text-orange-500">Centre Responses</span>
                                    </h2>
                                    <p className={`text-xs font-bold opacity-40 uppercase tracking-widest mt-1`}>
                                        Test: {selectedTest?.name}
                                    </p>
                                </div>
                            </div>
                            <div className="flex items-center gap-3">
                                <button
                                    onClick={handleExportCentreSummary}
                                    className="px-5 py-2.5 bg-emerald-600 hover:bg-emerald-700 text-white font-black text-[10px] uppercase tracking-widest flex items-center gap-2 rounded-[5px] transition-all shadow-lg shadow-emerald-600/20 active:scale-95 cursor-pointer"
                                    title="Export centre-wise count of students who gave the exam"
                                >
                                    <FileSpreadsheet size={14} />
                                    EXPORT CENTRE SUMMARY
                                </button>
                                <button
                                    onClick={() => handleOpenExportModal('all')}
                                    className="px-5 py-2.5 bg-orange-600 hover:bg-orange-700 text-white font-black text-[10px] uppercase tracking-widest flex items-center gap-2 rounded-[5px] transition-all shadow-lg shadow-orange-500/20 active:scale-95 cursor-pointer"
                                >
                                    <Download size={14} />
                                    EXPORT RESPONSES
                                </button>
                                <button
                                    onClick={() => handleViewCentres(selectedTest)}
                                    className={`p-3 rounded-[5px] border transition-all ${isDarkMode ? 'bg-white/5 border-white/10 text-blue-400' : 'bg-white border-slate-200 text-blue-500'}`}
                                >
                                    <RefreshCw size={20} className={isCentresLoading ? 'animate-spin' : ''} />
                                </button>
                            </div>
                        </div>
                    </div>

                    {/* Centres Table */}
                    <div className={`rounded-[5px] border overflow-hidden shadow-2xl ${isDarkMode ? 'bg-[#10141D] border-white/5 shadow-black/40' : 'bg-white border-slate-100 shadow-slate-200/50'}`}>
                        <div className="overflow-x-auto">
                            <table className="w-full text-left">
                                <thead>
                                    <tr className={`text-[10px] font-black uppercase tracking-widest border-b ${isDarkMode ? 'bg-white/5 text-slate-500 border-white/5' : 'bg-slate-50 text-slate-400 border-slate-100'}`}>
                                        <th className="py-5 px-6">#</th>
                                        <th className="py-5 px-6">Centre Name</th>
                                        <th className="py-5 px-6 text-center">Attempted Students</th>
                                        <th className="py-5 px-6 text-right">Actions</th>
                                    </tr>
                                </thead>
                                <tbody className={`divide-y ${isDarkMode ? 'divide-white/5' : 'divide-slate-50'}`}>
                                    {isCentresLoading && centres.length === 0 ? (
                                        Array(5).fill(0).map((_, i) => (
                                            <tr key={i} className="animate-pulse">
                                                <td colSpan="4" className="py-8 px-6">
                                                    <div className={`h-4 rounded-full ${isDarkMode ? 'bg-white/5' : 'bg-slate-100'}`} />
                                                </td>
                                            </tr>
                                        ))
                                    ) : centres.length === 0 ? (
                                        <tr>
                                            <td colSpan="4" className="py-20 text-center opacity-20 font-black uppercase tracking-widest">No Centres Found</td>
                                        </tr>
                                    ) : centres.map((centre, index) => (
                                        <tr key={centre.id} className={`group transition-all ${isDarkMode ? 'hover:bg-white/2' : 'hover:bg-blue-50/30'}`}>
                                            <td className="py-5 px-6 text-xs font-black opacity-30">{index + 1}</td>
                                            <td className="py-5 px-6">
                                                <div className="flex flex-col">
                                                    <span className="text-xs font-black uppercase tracking-tight">{centre.centre_details?.name}</span>
                                                    <span className="text-[9px] font-bold opacity-40">{centre.centre_details?.code}</span>
                                                </div>
                                            </td>
                                            <td className="py-5 px-6 text-center">
                                                <div className="flex items-center justify-center gap-2 text-orange-500">
                                                    <Users size={13} strokeWidth={3} />
                                                    <span className="text-sm font-black tracking-tight">{centre.submission_count || 0}</span>
                                                </div>
                                            </td>

                                            <td className="py-5 px-6 text-right">
                                                <div className="flex items-center justify-end gap-3">
                                                    <button
                                                        onClick={() => handleOpenExportModal(centre.centre_details?.code)}
                                                        title="Export this centre data"
                                                        className={`px-4 py-2 rounded-[5px] text-[10px] font-black uppercase tracking-widest transition-all border flex items-center gap-1.5 active:scale-95 cursor-pointer ${isDarkMode ? 'bg-white/5 border-white/10 text-orange-400 hover:bg-orange-500/10 hover:border-orange-500/30' : 'bg-white border-slate-200 text-orange-600 hover:bg-orange-50 hover:border-orange-300'}`}
                                                    >
                                                        <Download size={12} />
                                                        Export
                                                    </button>
                                                    <button
                                                        onClick={() => handleViewSubmissions(centre)}
                                                        className="px-6 py-2 bg-blue-500 hover:bg-blue-600 text-white rounded-[5px] text-[10px] font-black uppercase tracking-widest transition-all shadow-lg shadow-blue-500/20 active:scale-95"
                                                    >
                                                        Students
                                                    </button>
                                                </div>
                                            </td>
                                        </tr>
                                    ))}
                                </tbody>
                            </table>
                        </div>
                    </div>
                </div>
            )}

            {viewMode === 'STUDENTS' && (() => {
                const notStartedCount = Math.max(0, studentTotalAll - attemptedCountSummary);

                return (
                    <div className="animate-in fade-in slide-in-from-right-4 duration-500">
                        {/* Students Page Header */}
                        <div className={`p-6 rounded-[5px] border shadow-xl mb-6 ${isDarkMode ? 'bg-[#10141D] border-white/5' : 'bg-white border-slate-200 shadow-slate-200/50'}`}>
                            <div className="flex flex-wrap justify-between items-center gap-4 mb-4">
                                <div className="flex items-center gap-4">
                                    <button
                                        onClick={() => setViewMode('CENTRES')}
                                        className={`p-2 rounded-[5px] border transition-all ${isDarkMode ? 'bg-white/5 border-white/10 text-slate-400 hover:text-white' : 'bg-white border-slate-200 text-slate-500 hover:bg-slate-50'}`}
                                    >
                                        <ChevronLeft size={20} />
                                    </button>
                                    <div>
                                        <h2 className="text-2xl font-black tracking-tight uppercase">
                                            <span className="text-orange-500">{selectedCentre?.centre_details?.name}</span> Responses
                                        </h2>
                                        <p className={`text-[10px] font-black opacity-40 uppercase tracking-[0.2em] mt-1`}>
                                            Test: {selectedTest?.name} ({selectedTest?.code})
                                        </p>
                                    </div>
                                </div>
                                <div className="flex items-center gap-3">
                                    <form
                                        onSubmit={(e) => {
                                            e.preventDefault();
                                            setDebouncedStudentSearch(studentSearch.trim());
                                            e.currentTarget.querySelector('input')?.blur();
                                        }}
                                        className="relative"
                                        noValidate
                                    >
                                        <Search className="absolute left-3 top-1/2 -translate-y-1/2 opacity-40" size={15} />
                                        <input
                                            type="search"
                                            enterKeyHint="search"
                                            inputMode="search"
                                            placeholder="Search name / email / enroll..."
                                            value={studentSearch}
                                            onChange={e => setStudentSearch(e.target.value)}
                                            className={`pl-9 pr-4 py-2 rounded-[5px] border text-xs font-bold outline-none w-64 [&::-webkit-search-cancel-button]:appearance-none ${isDarkMode ? 'bg-white/5 border-white/10 text-white' : 'bg-slate-50 border-slate-200'}`}
                                        />
                                    </form>
                                    <button
                                        onClick={() => handleViewSubmissions(selectedCentre, true)}
                                        className={`p-2.5 rounded-[5px] border transition-all ${isDarkMode ? 'bg-white/5 border-white/10 text-blue-400' : 'bg-white border-slate-200 text-blue-500'}`}
                                    >
                                        <RefreshCw size={18} className={isSubmissionsLoading ? 'animate-spin' : ''} />
                                    </button>
                                </div>
                            </div>
                            {/* Filter Pills + Stats */}
                            <div className="flex flex-wrap items-center gap-3">
                                {[['all', 'All Students'], ['attempted', '✓ Attempted'], ['not_attempted', '✗ Not Attempted'], ['in_progress', '⏳ In Progress']].map(([val, label]) => (
                                    <button
                                        key={val}
                                        onClick={() => setStudentFilter(val)}
                                        className={`px-3 py-1.5 rounded-[5px] text-[10px] font-black uppercase tracking-widest transition-all border ${studentFilter === val
                                            ? 'bg-orange-500 text-white border-orange-500 shadow-lg shadow-orange-500/20'
                                            : isDarkMode ? 'bg-white/5 border-white/10 text-slate-400 hover:text-white' : 'bg-slate-50 border-slate-200 text-slate-500 hover:bg-slate-100'
                                            }`}
                                    >
                                        {label}
                                    </button>
                                ))}
                                <div className={`ml-auto flex items-center gap-3 text-[10px] font-black uppercase tracking-widest`}>
                                    <span className="text-orange-500">{attemptedCountSummary} Started</span>
                                    <span className="opacity-30">·</span>
                                    <span className={isDarkMode ? 'text-slate-500' : 'text-slate-400'}>
                                        {notStartedCount} {(selectedTest?.is_over || (selectedCentre?.end_time && new Date(selectedCentre.end_time) < new Date())) ? 'Missed' : 'Not Started'}
                                    </span>
                                    <span className="opacity-30">·</span>
                                    <span className="text-blue-500">{showingCountSummary} Showing</span>
                                </div>
                            </div>
                        </div>

                        {/* Students Table */}
                        <div className={`rounded-[5px] border overflow-hidden shadow-2xl ${isDarkMode ? 'bg-[#10141D] border-white/5 shadow-black/40' : 'bg-white border-slate-100 shadow-slate-200/50'}`}>
                            <div className="overflow-x-auto">
                                <table className="w-full text-left">
                                    <thead>
                                        <tr className={`text-[10px] font-black uppercase tracking-widest border-b ${isDarkMode ? 'bg-white/5 text-slate-500 border-white/5' : 'bg-slate-50 text-slate-400 border-slate-100'}`}>
                                            <th className="py-5 px-6 text-center w-14">#</th>
                                            <th className="py-5 px-6">Name</th>
                                            <th className="py-5 px-6">Email</th>
                                            <th className="py-5 px-6">Enroll Number</th>
                                            <th className="py-5 px-6">Section</th>
                                            <th className="py-5 px-6 text-center">Status</th>
                                            <th className="py-5 px-4 text-center">Resume</th>
                                            <th className="py-5 px-4 text-center">Delete</th>
                                            <th className="py-5 px-4 text-center">Force Delete</th>
                                        </tr>
                                    </thead>
                                    <tbody className={`divide-y ${isDarkMode ? 'divide-white/5' : 'divide-slate-50'}`}>
                                        {isSubmissionsLoading ? (
                                            Array(5).fill(0).map((_, i) => (
                                                <tr key={i} className="animate-pulse">
                                                    <td colSpan="9" className="py-8 px-6">
                                                        <div className={`h-4 rounded-full ${isDarkMode ? 'bg-white/5' : 'bg-slate-100'}`} />
                                                    </td>
                                                </tr>
                                            ))
                                        ) : currentSubmissions.length === 0 ? (
                                            <tr>
                                                <td colSpan="9" className="py-20 text-center opacity-20 font-black uppercase tracking-widest">No Students Found</td>
                                            </tr>
                                        ) : currentSubmissions.map((sub, index) => {
                                            const hasSession = getNormalizedStatus(sub.status) !== 'available';
                                            const canUnlock = hasSession && !sub.allow_resume;
                                            const alreadyUnlocked = sub.allow_resume;
                                            const currentStatus = getNormalizedStatus(sub.status);
                                            return (
                                                <tr key={sub.student_id ? `${sub.student_id}-${index}` : `erp-${index}`} className={`group transition-all ${hasSession ? (isDarkMode ? 'hover:bg-white/2' : 'hover:bg-blue-50/5') : ''
                                                    }`}>
                                                    <td className="py-5 px-6 text-xs text-center font-black opacity-30">{(studentCurrentPage - 1) * studentItemsPerPage + index + 1}</td>
                                                    <td className="py-5 px-6">
                                                        <div className="flex flex-col">
                                                            <span className="text-xs font-black uppercase tracking-tight">{sub.student_name}</span>
                                                            <span className="text-[9px] font-bold opacity-40 uppercase tracking-tighter">
                                                                {sub.username}
                                                            </span>
                                                        </div>
                                                    </td>
                                                    <td className="py-5 px-6">
                                                        <span className="text-[10px] font-bold opacity-60 lowercase">{sub.email || '---'}</span>
                                                    </td>
                                                    <td className="py-5 px-6">
                                                        <span className={`text-[10px] font-black tracking-widest ${sub.enroll_number === 'ID MISSING' ? 'text-red-500/80 animate-pulse' : 'opacity-70 font-mono text-xs'}`}>
                                                            {sub.enroll_number}
                                                        </span>
                                                    </td>
                                                    <td className="py-5 px-6">
                                                        <div className="flex flex-col gap-1">
                                                            <span className={`text-[11px] font-mono font-black uppercase tracking-tighter ${sub.is_section_mismatched
                                                                ? 'text-orange-600'
                                                                : 'opacity-60'
                                                                }`}>
                                                                {sub.section || '---'}
                                                            </span>
                                                            {sub.is_section_mismatched && (
                                                                <span className="text-[8px] font-black bg-orange-500 text-white px-1.5 py-0.5 rounded-[2px] w-fit uppercase tracking-tighter animate-pulse">
                                                                    Section Mismatch
                                                                </span>
                                                            )}
                                                        </div>
                                                    </td>
                                                    {/* Status Badge */}
                                                    <td className="py-5 px-6 text-center">
                                                        {(currentStatus === 'available' || currentStatus === 'not started') && (
                                                            (selectedTest?.is_over || (selectedCentre?.end_time && new Date(selectedCentre.end_time) < new Date())) ? (
                                                                <span className="px-2 py-1 rounded-[4px] text-[9px] font-black uppercase tracking-widest whitespace-nowrap bg-red-500/15 text-red-500 border border-red-500/20">Missed</span>
                                                            ) : (
                                                                <span className={`px-2 py-1 rounded-[4px] text-[9px] font-black uppercase tracking-widest whitespace-nowrap ${isDarkMode ? 'bg-slate-700 text-slate-400' : 'bg-slate-100 text-slate-500'}`}>Not Started</span>
                                                            )
                                                        )}
                                                        {currentStatus === 'in progress' && (
                                                            <span className="px-2 py-1 rounded-[4px] text-[9px] font-black uppercase tracking-widest whitespace-nowrap bg-amber-500/15 text-amber-500 border border-amber-500/20 animate-pulse">In Progress</span>
                                                        )}
                                                        {currentStatus === 'submitted' && (
                                                            <span className="px-2 py-1 rounded-[4px] text-[9px] font-black uppercase tracking-widest whitespace-nowrap bg-emerald-500/15 text-emerald-500 border border-emerald-500/20">Submitted</span>
                                                        )}
                                                    </td>
                                                    {/* Resume Button */}
                                                    <td className="py-5 px-4 text-center">
                                                        {alreadyUnlocked ? (
                                                            <span className="px-4 py-2 rounded-[5px] text-[9px] font-black uppercase tracking-widest bg-emerald-500/10 text-emerald-500 border border-emerald-500/20 inline-flex items-center gap-1">
                                                                ✓ Unlocked
                                                            </span>
                                                        ) : (
                                                            <button
                                                                onClick={() => handleResumeSession(sub.student_id, sub.student_name)}
                                                                disabled={!canUnlock}
                                                                title={!hasSession ? 'Student has not started the exam yet' : 'Click to allow resume'}
                                                                className={`px-4 py-2 rounded-[5px] text-[9px] font-black uppercase tracking-widest transition-all active:scale-95 ${canUnlock
                                                                    ? 'bg-blue-600 hover:bg-blue-700 text-white shadow-lg shadow-blue-600/30 cursor-pointer'
                                                                    : isDarkMode ? 'bg-white/5 text-slate-600 cursor-not-allowed' : 'bg-slate-100 text-slate-400 cursor-not-allowed'
                                                                    }`}
                                                            >
                                                                Resume
                                                            </button>
                                                        )}
                                                    </td>
                                                    <td className="py-5 px-4 text-center">
                                                        <button
                                                            onClick={() => handleResetSession(sub.student_id, sub.student_name)}
                                                            disabled={!hasSession}
                                                            className={`px-4 py-2 rounded-[5px] text-[9px] font-black uppercase tracking-widest transition-all active:scale-95 ${hasSession
                                                                ? 'bg-red-500 hover:bg-red-600 text-white shadow-lg shadow-red-500/30'
                                                                : isDarkMode ? 'bg-white/5 text-slate-600 cursor-not-allowed' : 'bg-slate-100 text-slate-400 cursor-not-allowed'
                                                                }`}
                                                        >
                                                            Delete
                                                        </button>
                                                    </td>
                                                    <td className="py-5 px-4 text-center">
                                                        <button
                                                            onClick={() => handleResetSession(sub.student_id, sub.student_name)}
                                                            className="px-4 py-2 rounded-[5px] bg-white border border-slate-200 text-slate-400 text-[9px] font-black uppercase tracking-widest hover:border-red-500 hover:text-red-500 transition-all active:scale-95"
                                                        >
                                                            Force Delete
                                                        </button>
                                                    </td>
                                                </tr>
                                            );
                                        })}
                                    </tbody>
                                </table>
                            </div>
                        </div>

                        {/* Student Pagination */}
                        {studentPageCount > 1 && (
                            <div className={`mt-4 p-4 flex flex-col sm:flex-row items-center justify-between gap-4 border-t ${isDarkMode ? 'border-white/5' : 'border-slate-200'}`}>
                                <div className={`text-xs font-bold uppercase tracking-wider ${isDarkMode ? 'text-slate-500' : 'text-slate-400'}`}>
                                    Showing {(studentCurrentPage - 1) * studentItemsPerPage + 1} to {Math.min(studentCurrentPage * studentItemsPerPage, studentTotalCount)} of {studentTotalCount} Students
                                </div>
                                
                                <div className="flex items-center gap-2">
                                    <button
                                        onClick={() => setStudentCurrentPage(1)}
                                        disabled={studentCurrentPage === 1}
                                        className={`px-3 py-2 rounded-[5px] text-[10px] font-black uppercase transition-all ${studentCurrentPage === 1 ? 'opacity-30 cursor-not-allowed' : 'hover:bg-orange-500 hover:text-white'} ${isDarkMode ? 'bg-white/5' : 'bg-white border border-slate-200'}`}
                                    >
                                        First
                                    </button>
                                    <button
                                        onClick={() => setStudentCurrentPage(p => Math.max(1, p - 1))}
                                        disabled={studentCurrentPage === 1}
                                        className={`p-2 rounded-[5px] transition-all ${studentCurrentPage === 1 ? 'opacity-30 cursor-not-allowed' : 'hover:bg-orange-500 hover:text-white'} ${isDarkMode ? 'bg-white/5' : 'bg-white border border-slate-200'}`}
                                    >
                                        <ChevronLeft size={16} />
                                    </button>

                                    <div className="flex items-center gap-1 mx-2">
                                        {Array.from({ length: Math.min(studentPageCount, 5) }, (_, i) => {
                                            let pageNum;
                                            if (studentPageCount <= 5) pageNum = i + 1;
                                            else if (studentCurrentPage <= 3) pageNum = i + 1;
                                            else if (studentCurrentPage >= studentPageCount - 2) pageNum = studentPageCount - 4 + i;
                                            else pageNum = studentCurrentPage - 2 + i;

                                            return (
                                                <button
                                                    key={pageNum}
                                                    onClick={() => setStudentCurrentPage(pageNum)}
                                                    className={`w-8 h-8 rounded-[5px] text-xs font-black transition-all ${studentCurrentPage === pageNum ? 'bg-orange-500 text-white shadow-lg shadow-orange-500/30' : `hover:bg-orange-500/10 ${isDarkMode ? 'text-slate-400' : 'text-slate-500'}`}`}
                                                >
                                                    {pageNum}
                                                </button>
                                            );
                                        })}
                                    </div>

                                    <button
                                        onClick={() => setStudentCurrentPage(p => Math.min(studentPageCount, p + 1))}
                                        disabled={studentCurrentPage === studentPageCount}
                                        className={`p-2 rounded-[5px] transition-all ${studentCurrentPage === studentPageCount ? 'opacity-30 cursor-not-allowed' : 'hover:bg-orange-500 hover:text-white'} ${isDarkMode ? 'bg-white/5' : 'bg-white border border-slate-200'}`}
                                    >
                                        <ChevronRight size={16} />
                                    </button>
                                    <button
                                        onClick={() => setStudentCurrentPage(studentPageCount)}
                                        disabled={studentCurrentPage === studentPageCount}
                                        className={`px-3 py-2 rounded-[5px] text-[10px] font-black uppercase transition-all ${studentCurrentPage === studentPageCount ? 'opacity-30 cursor-not-allowed' : 'hover:bg-orange-500 hover:text-white'} ${isDarkMode ? 'bg-white/5' : 'bg-white border border-slate-200'}`}
                                    >
                                        Last
                                    </button>
                                </div>
                            </div>
                        )}
                    </div>
                );
            })()}
            
            {uploadModal.isOpen && (
                <div className="fixed inset-0 z-[100] flex items-center justify-center p-4 bg-black/60 backdrop-blur-sm animate-in fade-in duration-200">
                    <div className={`w-full max-w-md rounded-xl shadow-2xl border ${isDarkMode ? 'bg-[#10141D] border-white/10' : 'bg-white border-slate-200'} overflow-hidden flex flex-col`}>
                        <div className={`p-6 border-b ${isDarkMode ? 'border-white/5' : 'border-slate-100'}`}>
                            <h2 className="text-lg font-black tracking-tight flex items-center gap-2">
                                <UploadCloud size={20} className="text-blue-500" />
                                Upload OMR Excel
                            </h2>
                            <p className={`mt-1 text-xs font-bold ${isDarkMode ? 'text-slate-400' : 'text-slate-500'}`}>
                                For test: <span className="text-blue-500">{uploadModal.testName}</span>
                            </p>
                        </div>
                        
                        <div className="p-6 flex flex-col gap-4">
                            <div className={`w-full border-2 border-dashed rounded-lg p-6 flex flex-col items-center justify-center transition-colors ${isDarkMode ? 'border-white/10 hover:border-blue-500/50 bg-white/2' : 'border-slate-200 hover:border-blue-500/50 bg-slate-50'}`}>
                                <UploadCloud size={32} className={`mb-3 ${isDarkMode ? 'text-slate-600' : 'text-slate-400'}`} />
                                <label className="cursor-pointer text-center">
                                    <span className="px-4 py-2 rounded-md bg-blue-500 text-white text-xs font-black uppercase tracking-widest hover:bg-blue-600 transition-colors inline-block mb-2">
                                        Choose File
                                    </span>
                                    <input 
                                        type="file" 
                                        accept=".xlsx, .xls, .csv" 
                                        className="hidden" 
                                        onChange={(e) => setUploadFile(e.target.files[0])}
                                    />
                                </label>
                                <p className={`text-xs font-bold text-center mt-2 ${isDarkMode ? 'text-slate-400' : 'text-slate-500'}`}>
                                    {uploadFile ? uploadFile.name : 'No file selected'}
                                </p>
                            </div>
                            
                            <label className="flex items-center gap-2 cursor-pointer mt-1 px-2">
                                <input 
                                    type="checkbox" 
                                    className="w-4 h-4 rounded border-slate-300 text-blue-500 focus:ring-blue-500"
                                    checked={replaceExisting}
                                    onChange={(e) => setReplaceExisting(e.target.checked)}
                                />
                                <span className={`text-xs font-bold ${isDarkMode ? 'text-slate-300' : 'text-slate-600'}`}>
                                    Replace all existing Excel data for this test
                                </span>
                            </label>
                        </div>

                        <div className={`p-4 border-t flex justify-end gap-3 ${isDarkMode ? 'bg-white/5 border-white/5' : 'bg-slate-50 border-slate-100'}`}>
                            <button
                                onClick={() => {
                                    setUploadModal({ isOpen: false, testId: null, testName: '' });
                                    setUploadFile(null);
                                    setReplaceExisting(false);
                                }}
                                className={`px-5 py-2.5 rounded-[5px] text-[10px] font-black uppercase tracking-widest transition-all ${isDarkMode ? 'bg-white/5 hover:bg-white/10 text-slate-300' : 'bg-white border border-slate-200 hover:bg-slate-50 text-slate-600'}`}
                            >
                                Cancel
                            </button>
                            <button
                                onClick={handleUploadExcel}
                                disabled={!uploadFile || isUploading}
                                className={`px-5 py-2.5 rounded-[5px] text-[10px] font-black uppercase tracking-widest transition-all flex items-center gap-2 ${
                                    !uploadFile || isUploading 
                                    ? 'bg-blue-500/50 cursor-not-allowed text-white/70' 
                                    : 'bg-blue-500 hover:bg-blue-600 active:scale-95 text-white shadow-lg shadow-blue-500/20'
                                }`}
                            >
                                {isUploading ? <RefreshCw size={14} className="animate-spin" /> : <UploadCloud size={14} />}
                                {isUploading ? 'Uploading...' : 'Upload Data'}
                            </button>
                        </div>
                    </div>
                </div>
            )}

            <ConfirmationModal />
            <SuccessModal />

            {/* ===== Failed Records Modal ===== */}
            {failedModal.isOpen && (
                <div className="fixed inset-0 z-[200] flex items-center justify-center p-4 bg-black/70 backdrop-blur-sm animate-in fade-in duration-200">
                    <div className={`w-full max-w-3xl rounded-xl shadow-2xl border flex flex-col max-h-[90vh] ${isDarkMode ? 'bg-[#10141D] border-white/10' : 'bg-white border-slate-200'}`}>
                        {/* Header */}
                        <div className={`p-6 border-b flex items-start justify-between ${isDarkMode ? 'border-white/5' : 'border-slate-100'}`}>
                            <div>
                                <h2 className="text-lg font-black tracking-tight flex items-center gap-2">
                                    <AlertTriangle size={20} className="text-amber-500" />
                                    Failed OMR Records
                                </h2>
                                <p className={`mt-1 text-xs font-bold ${isDarkMode ? 'text-slate-400' : 'text-slate-500'}`}>
                                    Test: <span className="text-amber-500">{failedModal.testName}</span>
                                </p>
                                <p className={`mt-1 text-[10px] font-bold opacity-60 ${isDarkMode ? 'text-slate-400' : 'text-slate-500'}`}>
                                    Edit the enrollment numbers below and click "Retry Upload" to resolve them.
                                </p>
                            </div>
                            <button
                                onClick={() => setFailedModal({ isOpen: false, testId: null, testName: '' })}
                                className={`p-2 rounded-lg transition-colors ${isDarkMode ? 'hover:bg-white/10 text-slate-400' : 'hover:bg-slate-100 text-slate-500'}`}
                            >
                                <X size={18} />
                            </button>
                        </div>

                        {/* Body */}
                        <div className="overflow-y-auto flex-1 p-4">
                            {isFetchingFailed ? (
                                <div className="flex items-center justify-center py-16">
                                    <RefreshCw size={32} className="animate-spin text-amber-500" />
                                </div>
                            ) : failedRecords.length === 0 ? (
                                <div className="flex flex-col items-center justify-center py-16 opacity-30">
                                    <CheckSquare size={48} />
                                    <p className="mt-4 text-sm font-black uppercase tracking-widest">All Resolved!</p>
                                </div>
                            ) : (
                                <table className="w-full text-left">
                                    <thead>
                                        <tr className={`text-[9px] font-black uppercase tracking-widest border-b ${isDarkMode ? 'text-slate-500 border-white/5' : 'text-slate-400 border-slate-100'}`}>
                                            <th className="py-3 px-3 w-10">
                                                <input 
                                                    type="checkbox" 
                                                    checked={failedRecords.length > 0 && selectedFailedRecords.length === failedRecords.length}
                                                    onChange={(e) => {
                                                        if (e.target.checked) setSelectedFailedRecords(failedRecords.map(r => r.id));
                                                        else setSelectedFailedRecords([]);
                                                    }}
                                                    className="accent-amber-500 cursor-pointer"
                                                />
                                            </th>
                                            <th className="py-3 px-3">#</th>
                                            <th className="py-3 px-3">Row No.</th>
                                            <th className="py-3 px-3">Original Enrollment</th>
                                            <th className="py-3 px-3">Corrected Enrollment</th>
                                            <th className="py-3 px-3">Data</th>
                                        </tr>
                                    </thead>
                                    <tbody className={`divide-y ${isDarkMode ? 'divide-white/5' : 'divide-slate-50'}`}>
                                        {failedRecords.map((record, idx) => (
                                            <tr key={record.id} className={`group ${isDarkMode ? 'hover:bg-white/[0.02]' : 'hover:bg-amber-50/30'}`}>
                                                <td className="py-3 px-3">
                                                    <input 
                                                        type="checkbox" 
                                                        checked={selectedFailedRecords.includes(record.id)}
                                                        onChange={(e) => {
                                                            if (e.target.checked) setSelectedFailedRecords(prev => [...prev, record.id]);
                                                            else setSelectedFailedRecords(prev => prev.filter(id => id !== record.id));
                                                        }}
                                                        className="accent-amber-500 cursor-pointer"
                                                    />
                                                </td>
                                                <td className="py-3 px-3 text-xs font-black opacity-30">{idx + 1}</td>
                                                <td className="py-3 px-3 text-[10px] font-bold opacity-60">Row {record.row_num || '—'}</td>
                                                <td className="py-3 px-3">
                                                    <span className={`text-[10px] font-mono font-bold px-2 py-1 rounded ${isDarkMode ? 'bg-red-500/10 text-red-400' : 'bg-red-50 text-red-500'}`}>
                                                        {record.original_enrollment}
                                                    </span>
                                                </td>
                                                <td className="py-3 px-3">
                                                    <div className="flex items-center gap-2">
                                                        <Edit3 size={11} className="opacity-40 shrink-0" />
                                                        <input
                                                            type="text"
                                                            value={editedEnrollments[record.id] ?? record.original_enrollment}
                                                            onChange={(e) => setEditedEnrollments(prev => ({ ...prev, [record.id]: e.target.value.toUpperCase() }))}
                                                            className={`w-full text-[11px] font-mono font-bold px-2 py-1.5 rounded-[5px] border outline-none transition-all
                                                                ${isDarkMode
                                                                    ? 'bg-white/5 border-white/10 text-white focus:border-amber-500/60'
                                                                    : 'bg-slate-50 border-slate-200 text-slate-900 focus:border-amber-500/60'}`}
                                                            placeholder="Enter correct enrollment"
                                                        />
                                                    </div>
                                                </td>
                                                <td className="py-3 px-3">
                                                    <span className={`text-[9px] font-bold px-2 py-1 rounded font-mono ${
                                                        record.sheet_type === 'score'
                                                            ? (isDarkMode ? 'bg-blue-500/10 text-blue-400' : 'bg-blue-50 text-blue-600')
                                                            : (isDarkMode ? 'bg-purple-500/10 text-purple-400' : 'bg-purple-50 text-purple-600')
                                                    }`}>
                                                        {record.sheet_type === 'score'
                                                            ? `Score: ${record.raw_data?.score ?? '—'}`
                                                            : `${Object.keys(record.raw_data || {}).length} answers`}
                                                    </span>
                                                </td>
                                            </tr>
                                        ))}
                                    </tbody>
                                </table>
                            )}
                        </div>

                        {/* Footer */}
                        {failedRecords.length > 0 && (
                            <div className={`p-4 border-t flex justify-between items-center ${isDarkMode ? 'bg-white/5 border-white/5' : 'bg-slate-50 border-slate-100'}`}>
                                <span className={`text-[10px] font-black uppercase tracking-widest ${isDarkMode ? 'text-slate-500' : 'text-slate-400'}`}>
                                    {failedRecords.length} record(s) pending
                                </span>
                                <div className="flex gap-3">
                                    <button
                                        onClick={() => setFailedModal({ isOpen: false, testId: null, testName: '' })}
                                        className={`px-5 py-2.5 rounded-[5px] text-[10px] font-black uppercase tracking-widest transition-all ${isDarkMode ? 'bg-white/5 hover:bg-white/10 text-slate-300' : 'bg-white border border-slate-200 hover:bg-slate-50 text-slate-600'}`}
                                    >
                                        Close
                                    </button>
                                    <button
                                        onClick={handleDeleteFailed}
                                        disabled={isDeletingFailed || selectedFailedRecords.length === 0}
                                        className={`px-5 py-2.5 rounded-[5px] text-[10px] font-black uppercase tracking-widest flex items-center gap-2 transition-all active:scale-95 shadow-lg
                                            ${isDeletingFailed || selectedFailedRecords.length === 0
                                                ? 'bg-red-500/30 cursor-not-allowed text-white/50 shadow-red-500/10'
                                                : 'bg-red-500 hover:bg-red-600 text-white shadow-red-500/20'}`}
                                    >
                                        {isDeletingFailed ? <RefreshCw size={13} className="animate-spin" /> : <Trash2 size={13} />}
                                        {isDeletingFailed ? 'Deleting...' : 'Delete Selected'}
                                    </button>
                                    <button
                                        onClick={handleRetryFailed}
                                        disabled={isRetrying}
                                        className={`px-5 py-2.5 rounded-[5px] text-[10px] font-black uppercase tracking-widest flex items-center gap-2 transition-all active:scale-95 shadow-lg
                                            ${isRetrying
                                                ? 'bg-amber-500/50 cursor-not-allowed text-white/70 shadow-amber-500/10'
                                                : 'bg-amber-500 hover:bg-amber-600 text-white shadow-amber-500/20'}`}
                                    >
                                        {isRetrying ? <RefreshCw size={13} className="animate-spin" /> : <UploadCloud size={13} />}
                                        {isRetrying ? 'Retrying...' : 'Retry Upload'}
                                    </button>
                                </div>
                            </div>
                        )}
                    </div>
                </div>
            )}

            {/* Export Options Modal */}
            {exportModal.isOpen && (
                <div className="fixed inset-0 z-[10000] flex items-center justify-center p-6 backdrop-blur-xl bg-black/60 animate-in fade-in zoom-in duration-300">
                    <div className={`w-full max-w-lg rounded-[8px] shadow-2xl overflow-hidden border ${isDarkMode ? 'bg-[#0F131A] border-white/10 text-white shadow-black/80' : 'bg-white border-slate-200 text-slate-800 shadow-slate-300/50'}`}>
                        {/* Modal Header */}
                        <div className={`p-6 border-b flex justify-between items-center ${isDarkMode ? 'border-white/10 bg-white/5' : 'border-slate-100 bg-slate-50'}`}>
                            <div className="flex items-center gap-3">
                                <div className="p-2.5 rounded-full bg-emerald-500/10 text-emerald-500 border border-emerald-500/20">
                                    <FileSpreadsheet size={20} />
                                </div>
                                <div>
                                    <h2 className="text-lg font-black uppercase tracking-tight">EXPORT CENTRE RESPONSES</h2>
                                    <p className="text-xs font-bold opacity-50">Test: {selectedTest?.name}</p>
                                </div>
                            </div>
                            <button
                                onClick={() => setExportModal({ isOpen: false, preselectedCentreCode: 'all' })}
                                className={`p-2 rounded-full transition-all ${isDarkMode ? 'hover:bg-white/10 text-slate-400' : 'hover:bg-slate-200 text-slate-500'}`}
                            >
                                <X size={18} />
                            </button>
                        </div>

                        {/* Modal Body */}
                        <div className="p-6 space-y-5">
                            {/* 1. Target Centre Scope */}
                            <div>
                                <label className="text-[11px] font-black uppercase tracking-widest opacity-60 block mb-2">
                                    1. Target Centre Scope
                                </label>
                                <select
                                    value={exportCentreFilter}
                                    onChange={(e) => setExportCentreFilter(e.target.value)}
                                    className={`w-full px-4 py-2.5 rounded-[5px] border text-xs font-bold outline-none transition-all ${isDarkMode ? 'bg-[#10141D] border-white/10 text-white' : 'bg-slate-50 border-slate-200 text-slate-800'}`}
                                >
                                    <option value="all">All Centres ({centres.length} centres)</option>
                                    {centres.map(c => (
                                        <option key={c.id || c.centre_details?.code} value={c.centre_details?.code}>
                                            {c.centre_details?.name} ({c.centre_details?.code}) — {c.submission_count || 0} Attempted
                                        </option>
                                    ))}
                                </select>
                            </div>

                            {/* 2. Student Status Filter */}
                            <div>
                                <label className="text-[11px] font-black uppercase tracking-widest opacity-60 block mb-2">
                                    2. Student Status Filter
                                </label>
                                <select
                                    value={exportStatusFilter}
                                    onChange={(e) => setExportStatusFilter(e.target.value)}
                                    className={`w-full px-4 py-2.5 rounded-[5px] border text-xs font-bold outline-none transition-all ${isDarkMode ? 'bg-[#10141D] border-white/10 text-white' : 'bg-slate-50 border-slate-200 text-slate-800'}`}
                                >
                                    <option value="all">All Students (Attempted & Not Attempted)</option>
                                    <option value="attempted">Attempted / Submitted Only</option>
                                    <option value="in_progress">In Progress Only</option>
                                    <option value="not_attempted">Not Attempted / Missed Only</option>
                                </select>
                            </div>
                        </div>

                        {/* Modal Footer */}
                        <div className={`p-6 border-t flex justify-end gap-3 ${isDarkMode ? 'border-white/10 bg-white/5' : 'border-slate-100 bg-slate-50'}`}>
                            <button
                                onClick={() => setExportModal({ isOpen: false, preselectedCentreCode: 'all' })}
                                disabled={isPreparingExport}
                                className={`px-5 py-2.5 rounded-[5px] text-[10px] font-black uppercase tracking-widest border transition-all ${isDarkMode ? 'border-white/10 text-slate-400 hover:text-white' : 'border-slate-200 text-slate-500 hover:bg-slate-100'}`}
                            >
                                Cancel
                            </button>
                            <button
                                onClick={handlePerformExport}
                                disabled={isPreparingExport}
                                className={`px-6 py-2.5 rounded-[5px] font-black text-[10px] uppercase tracking-widest text-white shadow-lg flex items-center gap-2 transition-all active:scale-95 cursor-pointer bg-emerald-600 hover:bg-emerald-700 shadow-emerald-600/30 ${isPreparingExport ? 'opacity-70 pointer-events-none' : ''}`}
                            >
                                {isPreparingExport ? <RefreshCw size={14} className="animate-spin" /> : <FileSpreadsheet size={14} />}
                                {isPreparingExport ? 'Exporting Excel...' : 'Export Excel File (.xlsx)'}
                            </button>
                        </div>
                    </div>
                </div>
            )}
        </div>
    );
};

export default TestResponses;
