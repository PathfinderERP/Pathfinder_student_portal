import React, { useState, useEffect, useCallback, useRef, useMemo, lazy, Suspense } from 'react';
import axios from 'axios';
import {
    LayoutDashboard, MapPin, Layers, FileText, Database,
    ShieldCheck, User, ExternalLink, Plus, RefreshCw, Clock, CheckCircle, Package,
    MessageSquare, Image, CircleDot, Compass, Activity,
    Contact, Home, LayoutGrid, PieChart, BookOpen, Star, Calendar, ArrowRightLeft, UserPlus,
    GraduationCap, UserCheck, Network
} from 'lucide-react';
import MentorshipConversionTab from '../components/tabs/MentorshipConversionTab';
import ReferralsCollectedTab from '../components/tabs/ReferralsCollectedTab';


// Common
import PortalLayout from '../components/common/PortalLayout';
import { useAuth } from '../context/AuthContext';
import { useTheme } from '../context/ThemeContext';

// Components
import DashboardOverview from './dashboard/DashboardOverview';
import StudentRegistry from './admin/StudentRegistry';
import TeacherRegistry from './admin/TeacherRegistry';
import CentreRegistry from './admin/CentreRegistry';
import SectionRegistry from './sections/SectionRegistry';
import CreateUserPage from './admin/CreateUserPage';
import CenterAdminManagement from './admin/CenterAdminManagement';
import HeadOfficeAdminManagement from './admin/HeadOfficeAdminManagement';
import OMRResultGenerate from './omr/OMRResultGenerate';
import OMRResult from './omr/OMRResult';
import ProfilePage from './profile/ProfilePage';
import SettingsPage from './settings/SettingsPage';
import UserManagementTable from './admin/UserManagementTable';
import LoginHistory from './admin/LoginHistory';
import MasterDataManagement from './admin/MasterDataManagement';
const TestCreate = lazy(() => import('./admin/tests/TestCreate'));
const TestAllotment = lazy(() => import('./admin/tests/TestAllotment'));
const TestResponses = lazy(() => import('./admin/tests/TestResponses'));
const MergeTestResult = lazy(() => import('./admin/tests/MergeTestResult'));
const TestResult = lazy(() => import('./admin/tests/TestResult'));
const StudentReviews = lazy(() => import('./admin/tests/StudentReviews'));
const PsychometricResponses = lazy(() => import('./admin/tests/PsychometricResponses'));
const ChapterTestResultsAdmin = lazy(() => import('./admin/tests/ChapterTestResultsAdmin'));
import QuestionBank from './admin/QuestionBank';

// Package Components
import PackageRegistry from './packages/PackageRegistry';
import PackageAddTest from './packages/PackageAddTest';
import PackageAddCourse from './packages/PackageAddCourse';
import PackageAllotment from './packages/PackageAllotment';
import PackageTestAnalysis from './packages/PackageTestAnalysis';

// Doubt Components
import AssignDoubt from './doubt/AssignDoubt';
import SolveDoubt from './doubt/SolveDoubt';
import ExternalPortal from './doubt/ExternalPortal';

// Content Components
import LibraryRegistry from './content/LibraryRegistry';
import MindMapRegistry from './content/MindMapRegistry';
import SolutionRegistry from './content/SolutionRegistry';
import NoticeRegistry from './content/NoticeRegistry';
import LiveClassRegistry from './content/LiveClassRegistry';
import VideoRegistry from './content/VideoRegistry';
import PenPaperTestRegistry from './content/PenPaperTestRegistry';
import HomeworkRegistry from './content/HomeworkRegistry';
import BannerRegistry from './content/BannerRegistry';
import SeminarRegistry from './content/SeminarRegistry';
import TestShiftRegistry from './content/TestShiftRegistry';
import GuideRegistry from './content/GuideRegistry';
import CommunityRegistry from './content/CommunityRegistry';
import GrievanceManagement from './admin/GrievanceManagement';
import ClassFeedbackManagement from './admin/ClassFeedbackManagement';
import StudentAttendancePage from './admin/StudentAttendancePage';
import StudentActivity from './admin/StudentActivity';
import TeacherActivity from './admin/TeacherActivity';
import EditUserModal from './modals/EditUserModal';
import PasswordResetModal from './modals/PasswordResetModal';
import DeleteUserModal from './modals/DeleteUserModal';
import ErrorBoundary from '../components/common/ErrorBoundary';

// Module-level flag — survives HMR hot-reloads and component remounts.
// Prevents the heavy erp-students (3.9 MB) fetch from repeating on every
// dashboard re-render or Vite hot-reload during development.
let _erpSyncAttempted = false;

const SystemDashboard = () => {
    const { user, updateProfile, getApiUrl, normalizeUser, lastUsername, lastPassword, token, loading: authLoading } = useAuth();
    const { isDarkMode } = useTheme();
    const [activeTab, setActiveTab] = useState('Dashboard');
    const [isUploading, setIsUploading] = useState(false);
    const [usersList, setUsersList] = useState([]);
    const [isUsersLoading, setIsUsersLoading] = useState(true);
    const [successMessage, setSuccessMessage] = useState('');
    const [passwordModalOpen, setPasswordModalOpen] = useState(false);
    const [selectedUserForPass, setSelectedUserForPass] = useState(null);
    const [isActionLoading, setIsActionLoading] = useState(false);
    const [editModalOpen, setEditModalOpen] = useState(false);
    const [selectedUserForEdit, setSelectedUserForEdit] = useState(null);
    const [deleteModalOpen, setDeleteModalOpen] = useState(false);
    const [selectedUserForDelete, setSelectedUserForDelete] = useState(null);
    const [loginHistory, setLoginHistory] = useState([]);
    const [isHistoryLoading, setIsHistoryLoading] = useState(true);
    const [erpStudents, setErpStudents] = useState([]);
    const [erpTeachers, setErpTeachers] = useState([]);
    const [erpCentres, setErpCentres] = useState([]);
    const [isERPLoading, setIsERPLoading] = useState(false);
    const [erpLoaded, setErpLoaded] = useState(false);
    const [dashboardStats, setDashboardStats] = useState({
        sections: null,
        questions: null
    });
    const [unassignedDoubtCount, setUnassignedDoubtCount] = useState(0);
    const [inProgressReferralCount, setInProgressReferralCount] = useState(0);
    const [masterSubTab, setMasterSubTab] = useState('Session');
    const [isCreateModalOpen, setIsCreateModalOpen] = useState(false);

    const [previousTab, setPreviousTab] = useState(null);

    const isSuperAdmin = user?.user_type === 'superadmin';

    // Filter students and centres by user assigned centres if user is not superadmin
    const userAssignedCentres = useMemo(() => {
        if (!user) return [];
        const assigned = user.assigned_centres || user.centres || [];
        if (!Array.isArray(assigned)) return [];
        return assigned.map(c => {
            if (typeof c === 'string') return c.trim().toLowerCase();
            return (c.name || c.code || c.id || '').trim().toLowerCase();
        }).filter(Boolean);
    }, [user]);

    const scopedCentres = useMemo(() => {
        if (isSuperAdmin || userAssignedCentres.length === 0) return erpCentres;
        return erpCentres.filter(c => {
            const cName = (c.name || c.centre_name || '').trim().toLowerCase();
            const cCode = (c.code || c.enterCode || c.id || '').trim().toLowerCase();
            return userAssignedCentres.some(ac => 
                ac === cName || ac === cCode || 
                (cName && (cName.includes(ac) || ac.includes(cName))) ||
                (cCode && (cCode.includes(ac) || ac.includes(cCode)))
            );
        });
    }, [erpCentres, isSuperAdmin, userAssignedCentres]);

    const scopedStudents = useMemo(() => {
        let list = erpStudents;
        if (!isSuperAdmin && userAssignedCentres.length > 0) {
            list = list.filter(std => {
                const stdCentre = (std.centre || std.centre_name || std.centreName || std.center || '').trim().toLowerCase();
                const stdCentreCode = (std.centreCode || std.centre_code || '').trim().toLowerCase();
                return userAssignedCentres.some(ac => 
                    ac === stdCentre || 
                    ac === stdCentreCode || 
                    (stdCentre && (stdCentre.includes(ac) || ac.includes(stdCentre))) ||
                    (stdCentreCode && (stdCentreCode.includes(ac) || ac.includes(stdCentreCode)))
                );
            });
            // Filter only active students for branch views
            list = list.filter(std => {
                if (std.is_active === false) return false;
                const admStatus = String(std.admissionStatus || std.admission_status || '').trim().toUpperCase();
                if (admStatus) {
                    return admStatus === 'ACTIVE' || admStatus === 'ADMITTED';
                }
                const status = String(std.status || std.student_status || '').trim().toLowerCase();
                if (status) {
                    return status !== 'inactive' && status !== 'dropped' && status !== 'suspended' && status !== 'left' && status !== 'cancelled';
                }
                return true;
            });
        }
        return list;
    }, [erpStudents, isSuperAdmin, userAssignedCentres]);

    // 1. User Management Actions
    const handleToggleStatus = async (userObj) => {
        setIsActionLoading(true);
        try {
            const apiUrl = getApiUrl();
            const token = localStorage.getItem('auth_token');
            await axios.patch(`${apiUrl}/api/users/${userObj.id}/`, { is_active: !userObj.is_active }, {
                headers: { 'Authorization': `Bearer ${token}` }
            });
            setUsersList(prev => prev.map(u => u.id === userObj.id ? { ...u, is_active: !u.is_active } : u));
            setSuccessMessage(`User "${userObj.username}" ${!userObj.is_active ? 'activated' : 'locked'} successfully`);
            setTimeout(() => setSuccessMessage(''), 3000);
        } catch (error) {
            console.error("Failed to toggle status", error);
            if (error.response?.status === 404) {
                setUsersList(prev => prev.filter(u => u.id !== userObj.id));
                alert(`User "${userObj.username}" not found. Entry removed.`);
            } else {
                alert("Failed to toggle user status");
            }
        } finally {
            setIsActionLoading(false);
        }
    };

    const handleDeleteUser = (userObj) => {
        if (userObj.id === user.id) {
            alert("You cannot delete your own account!");
            return;
        }
        setSelectedUserForDelete(userObj);
        setDeleteModalOpen(true);
    };

    const confirmDeleteUser = async () => {
        if (!selectedUserForDelete) return;
        setIsActionLoading(true);
        try {
            const apiUrl = getApiUrl();
            const token = localStorage.getItem('auth_token');
            await axios.delete(`${apiUrl}/api/users/${selectedUserForDelete.id}/`, {
                headers: { 'Authorization': `Bearer ${token}` }
            });
            setUsersList(prev => prev.filter(u => u.id !== selectedUserForDelete.id));
            setSuccessMessage("User deleted successfully");
            setTimeout(() => setSuccessMessage(''), 3000);
            setDeleteModalOpen(false);
            setSelectedUserForDelete(null);
        } catch (error) {
            console.error("Failed to delete user", error);
            if (error.response?.status === 404) {
                setUsersList(prev => prev.filter(u => u.id !== selectedUserForDelete.id));
                setDeleteModalOpen(false);
            } else {
                alert("Failed to delete user");
            }
        } finally {
            setIsActionLoading(false);
        }
    };

    const handleResetPassword = async (targetUser, newPass) => {
        setIsActionLoading(true);
        try {
            const apiUrl = getApiUrl();
            const token = localStorage.getItem('auth_token');
            await axios.post(`${apiUrl}/api/users/${targetUser.id}/change_password/`, { password: newPass }, {
                headers: { 'Authorization': `Bearer ${token}` }
            });
            setPasswordModalOpen(false);
            setSelectedUserForPass(null);
            setSuccessMessage("Password reset successfully!");
            setTimeout(() => setSuccessMessage(''), 3000);
        } catch (error) {
            console.error("Failed to reset password", error);
            alert("Failed to reset password");
        } finally {
            setIsActionLoading(false);
        }
    };

    const handleUpdateProfile = async (profileData) => {
        const formData = new FormData();
        Object.keys(profileData).forEach(key => formData.append(key, profileData[key]));
        setIsUploading(true);
        try {
            await updateProfile(formData);
            setSuccessMessage('Profile updated successfully!');
            setTimeout(() => setSuccessMessage(''), 3000);
        } catch (error) {
            console.error("Update failed", error);
        } finally {
            setIsUploading(false);
        }
    };

    // 2. Data Fetching
    useEffect(() => {
        if (activeTab.startsWith('Admin')) {
            const fetchUsers = async () => {
                if (authLoading) return;
                setIsUsersLoading(true);
                try {
                    const apiUrl = getApiUrl();
                    let params = {};
                    if (activeTab === 'Admin Student') params.user_type = 'student';
                    else if (activeTab === 'Admin Parent') params.user_type = 'parent';
                    else if (activeTab === 'Admin System') params.user_types = 'superadmin,admin,staff';

                    const response = await axios.get(`${apiUrl}/api/users/`, {
                        headers: { 'Authorization': `Bearer ${token}` },
                        params: params
                    });
                    let data = response.data;

                    // Filter out invalid users without a username
                    data = data.filter(u => u.username && String(u.username).trim() !== '');

                    if (activeTab === 'Admin Student') data = data.filter(u => u.user_type === 'student');
                    else if (activeTab === 'Admin Parent') data = data.filter(u => u.user_type === 'parent');
                    else if (activeTab === 'Admin System') data = data.filter(u => ['superadmin', 'admin', 'staff'].includes(u.user_type));

                    setUsersList(data.map(u => normalizeUser(u)));
                } catch (error) {
                    console.error("Failed to fetch users", error);
                } finally {
                    setIsUsersLoading(false);
                }
            };
            fetchUsers();
        }
    }, [activeTab, getApiUrl, normalizeUser, authLoading, token]);

    useEffect(() => {
        if (activeTab === 'Dashboard' || activeTab.startsWith('Admin')) {
            const fetchLoginHistory = async () => {
                if (authLoading) return;
                setIsHistoryLoading(true);
                try {
                    const apiUrl = getApiUrl();
                    const response = await axios.get(`${apiUrl}/api/login-history/?_t=${Date.now()}`, {
                        headers: { 'Authorization': `Bearer ${token}` }
                    });
                    setLoginHistory(response.data);
                } catch (error) {
                    console.error("Failed to fetch login history", error);
                } finally {
                    setIsHistoryLoading(false);
                }
            };
            fetchLoginHistory();
        }
    }, [activeTab, getApiUrl, authLoading, token]);

    const fetchDashboardStats = useCallback(async (forceRefresh = false) => {
        if (authLoading || !token) return;
        try {
            const apiUrl = getApiUrl();
            const config = {
                headers: { 'Authorization': `Bearer ${token}` },
                params: { refresh: forceRefresh }
            };
            const [secResp, qResp] = await Promise.all([
                axios.get(`${apiUrl}/api/sections/stats/`, config),
                axios.get(`${apiUrl}/api/questions/stats/`, config)
            ]);
            setDashboardStats({
                sections: secResp.data,
                questions: qResp.data
            });
        } catch (err) {
            console.error("Failed to fetch dashboard stats", err);
        }
    }, [token, getApiUrl, authLoading]);

    const fetchUnassignedDoubtCount = useCallback(async () => {
        if (authLoading || !token) return;
        if (!['superadmin', 'admin', 'staff'].includes(user?.user_type)) return;
        try {
            const apiUrl = getApiUrl();
            const response = await axios.get(`${apiUrl}/api/doubts/unassigned_count/`, {
                headers: { 'Authorization': `Bearer ${token}` }
            });
            setUnassignedDoubtCount(response.data.count || 0);
        } catch (err) {
            console.error("Failed to fetch unassigned doubt count", err);
        }
    }, [token, getApiUrl, authLoading, user?.user_type]);

    const fetchInProgressReferralCount = useCallback(async () => {
        if (authLoading || !token) return;
        try {
            const apiUrl = getApiUrl();
            const response = await axios.get(`${apiUrl}/api/referrals/`, {
                headers: { 'Authorization': `Bearer ${token}` }
            });
            const list = response.data?.data || (Array.isArray(response.data) ? response.data : []);
            const inProgress = list.filter(r => r.conversion_status !== 'Admitted' && r.conversion_status !== 'Dropped').length;
            setInProgressReferralCount(inProgress);
        } catch (err) {
            console.error("Failed to fetch in-progress referral count", err);
        }
    }, [token, getApiUrl, authLoading]);

    const syncERP = useCallback(async (isManual = false) => {
        if (!isManual && _erpSyncAttempted) return;
        if (authLoading || !token) return;

        setIsERPLoading(true);
        _erpSyncAttempted = true;

        if (isManual) {
            fetchDashboardStats(true); // Force real-time recount
            fetchUnassignedDoubtCount();
            fetchInProgressReferralCount();
        }

        try {
            const apiUrl = getApiUrl();

            const [studentsResp, centresResp, teachersResp] = await Promise.all([
                axios.get(`${apiUrl}/api/admin/erp-students/`, { headers: { 'Authorization': `Bearer ${token}` }, params: { refresh: isManual } }),
                axios.get(`${apiUrl}/api/admin/erp-centres/`, { headers: { 'Authorization': `Bearer ${token}` }, params: { refresh: isManual } }),
                axios.get(`${apiUrl}/api/admin/erp-teachers/`, { headers: { 'Authorization': `Bearer ${token}` }, params: { refresh: isManual } })
            ]);

            const students = Array.isArray(studentsResp.data?.data) ? studentsResp.data.data : (Array.isArray(studentsResp.data) ? studentsResp.data : []);
            const centres = Array.isArray(centresResp.data?.data) ? centresResp.data.data : (Array.isArray(centresResp.data) ? centresResp.data : []);
            const teachers = Array.isArray(teachersResp.data?.data) ? teachersResp.data.data : (Array.isArray(teachersResp.data) ? teachersResp.data : []);

            // Deduplicate centres by enterCode to prevent UI and stats errors
            const uniqueCentres = [];
            const seenCentreCodes = new Set();
            centres.forEach(c => {
                const code = c.enterCode || c.id || c.code;
                if (code && !seenCentreCodes.has(code)) {
                    uniqueCentres.push(c);
                    seenCentreCodes.add(code);
                }
            });

            setErpStudents(students);
            setErpCentres(uniqueCentres);
            setErpTeachers(teachers);
            setErpLoaded(true);
            console.log(`✅ ERP Sync: ${students.length} students, ${centres.length} centres, ${teachers.length} teachers`);
        } catch (err) {
            console.error("❌ ERP Sync Failed:", err);
            if (err.response) {
                console.error("Response data:", err.response.data);
                console.error("Status:", err.response.status);
            }
        } finally {
            setIsERPLoading(false);
            setErpLoaded(true);
        }
    }, [token, getApiUrl, authLoading, fetchDashboardStats, fetchUnassignedDoubtCount]);

    const initialFetchDone = useRef(false);
    useEffect(() => {
        if (authLoading || !token || initialFetchDone.current) return;

        syncERP();
        fetchDashboardStats();
        fetchUnassignedDoubtCount();
        fetchInProgressReferralCount();
        initialFetchDone.current = true;

        // 30-min interval aligns with the backend ERP cache TTL
        const interval = setInterval(() => {
            syncERP(false);
            fetchDashboardStats();
            fetchUnassignedDoubtCount();
            fetchInProgressReferralCount();
        }, 1800000);
        return () => clearInterval(interval);
    }, [authLoading, token, syncERP, fetchDashboardStats, fetchUnassignedDoubtCount, fetchInProgressReferralCount]);

    useEffect(() => {
        fetchUnassignedDoubtCount();
        fetchInProgressReferralCount();
    }, [activeTab, fetchUnassignedDoubtCount, fetchInProgressReferralCount]);

    // 3. Permissions & Sidebar
    const hasPermission = useCallback((moduleId, subModuleId = null) => {
        if (isSuperAdmin) return true;
        let perms = user?.permissions;
        if (typeof perms === 'string') {
            try { perms = JSON.parse(perms); } catch (e) { return false; }
        }
        if (!perms) return false;

        // Cross-module resolution for section_mgmt & admin_master_data
        if (moduleId === 'section_mgmt') {
            if (perms.section_mgmt?.view === true || perms.section_mgmt === true) return true;
            if (perms.admin_mgmt?.admin_master_data?.view === true) return true;
        }
        if (moduleId === 'admin_mgmt' && subModuleId === 'admin_master_data') {
            if (perms.admin_mgmt?.admin_master_data?.view === true) return true;
            if (perms.section_mgmt?.view === true || perms.section_mgmt === true) return true;
        }

        const mod = perms[moduleId];
        if (!mod) return false;

        if (subModuleId) {
            if (typeof mod === 'object') {
                return mod[subModuleId]?.view === true || mod[subModuleId] === true;
            }
            return false;
        }

        if (mod.view === true || mod === true) return true;
        if (typeof mod === 'object') {
            return Object.values(mod).some(sub => sub === true || (sub && sub.view === true));
        }
        return false;
    }, [isSuperAdmin, user?.permissions]);

    const sidebarItems = useMemo(() => [
        { id: 'dashboard', icon: LayoutDashboard, label: 'Dashboard', active: activeTab === 'Dashboard', onClick: () => setActiveTab('Dashboard') },
        { id: 'centre_mgmt', icon: MapPin, label: 'Centre Management', active: activeTab === 'Centre Management', onClick: () => setActiveTab('Centre Management') },
        { id: 'section_mgmt', icon: Layers, label: 'Section Management', active: activeTab === 'Section Management' || (activeTab === 'Admin Master Data' && masterSubTab === 'Section Management'), onClick: () => { setActiveTab('Admin Master Data'); setMasterSubTab('Section Management'); } },
        {
            id: 'test_mgmt', icon: FileText, label: 'Test Management', active: activeTab.startsWith('Test') || activeTab === 'Chapter Test Results' || activeTab === 'Psychometric Test' || activeTab === 'Student Reviews' || activeTab === 'Merge Test Result',
            subItems: [
                { id: 'test_create', label: 'Test Create', active: activeTab === 'Test Create', onClick: () => setActiveTab('Test Create') },
                { id: 'test_allotment', label: 'Test Allotment', active: activeTab === 'Test Allotment', onClick: () => setActiveTab('Test Allotment') },
                { id: 'test_responses', label: 'Test Responses', active: activeTab === 'Test Responses', onClick: () => setActiveTab('Test Responses') },
                { id: 'merge_test_result', label: 'Merge Test Result', active: activeTab === 'Merge Test Result', onClick: () => setActiveTab('Merge Test Result') },
                { id: 'test_result', label: 'Test Result', active: activeTab === 'Test Result', onClick: () => setActiveTab('Test Result') },
                { id: 'psychometric_responses', label: 'Psychometric Test', active: activeTab === 'Psychometric Test', onClick: () => setActiveTab('Psychometric Test') },
                { id: 'student_reviews', label: 'Student Reviews', active: activeTab === 'Student Reviews', onClick: () => setActiveTab('Student Reviews') },
                { id: 'chapter_test_results', label: 'Chapter Test Results', active: activeTab === 'Chapter Test Results', onClick: () => setActiveTab('Chapter Test Results') }
            ].filter(sub => hasPermission('test_mgmt', sub.id))
        },
        { id: 'question_bank', icon: Database, label: 'Question Bank', active: activeTab === 'Question Bank', onClick: () => setActiveTab('Question Bank') },
        {
            id: 'omr_mgmt', icon: FileText, label: 'OMR Management',
            active: activeTab.startsWith('OMR ') || activeTab === 'OMR Result Generate' || activeTab === 'OMR Result',
            subItems: [
                { id: 'test_create', label: 'Test Create', active: activeTab === 'OMR Test Create', onClick: () => setActiveTab('OMR Test Create') },
                { id: 'test_allotment', label: 'Test Allotment', active: activeTab === 'OMR Test Allotment', onClick: () => setActiveTab('OMR Test Allotment') },
                { id: 'test_responses', label: 'Test Responses', active: activeTab === 'OMR Test Responses', onClick: () => setActiveTab('OMR Test Responses') },
                { id: 'merge_test_result', label: 'Merge Test Result', active: activeTab === 'OMR Merge Test Result', onClick: () => setActiveTab('OMR Merge Test Result') },
                { id: 'test_result', label: 'Test Result', active: activeTab === 'OMR Test Result', onClick: () => setActiveTab('OMR Test Result') },
                { id: 'student_reviews', label: 'Student Reviews', active: activeTab === 'OMR Student Reviews', onClick: () => setActiveTab('OMR Student Reviews') }
            ].filter(sub => {
                return hasPermission('test_mgmt', sub.id);
            })
        },
        {
            id: 'package_mgmt', icon: Package, label: 'Package Management', active: activeTab.startsWith('Package') || activeTab.startsWith('Add Test') || activeTab.startsWith('Add Course') || activeTab.startsWith('Test Analysis'),
            subItems: [
                { id: 'create_package', label: 'Create Package', active: activeTab === 'Create Package', onClick: () => setActiveTab('Create Package') },
                { id: 'add_test', label: 'Add Test', active: activeTab === 'Add Test', onClick: () => setActiveTab('Add Test') },
                { id: 'add_course', label: 'Add Course', active: activeTab === 'Add Course', onClick: () => setActiveTab('Add Course') },
                { id: 'package_allotment', label: 'Package Allotment', active: activeTab === 'Package Allotment', onClick: () => setActiveTab('Package Allotment') },
                { id: 'test_analysis', label: 'Test Analysis', active: activeTab === 'Test Analysis', onClick: () => setActiveTab('Test Analysis') }
            ].filter(sub => hasPermission('package_mgmt', sub.id))
        },
        {
            id: 'doubt_mgmt', icon: FileText, label: 'Doubt Management',
            active: activeTab.startsWith('Doubt') || activeTab.startsWith('Assign Doubt') || activeTab.startsWith('Solve Doubt') || activeTab === 'Internal Portal' || activeTab === 'External Portal',
            badge: unassignedDoubtCount > 0 ? unassignedDoubtCount : null,
            subItems: [
                { id: 'assign_doubt', label: 'Internal Portal', active: activeTab === 'Internal Portal' || activeTab === 'Assign Doubt', onClick: () => setActiveTab('Internal Portal') },
                { id: 'external_portal', label: 'External Portal', active: activeTab === 'External Portal', onClick: () => setActiveTab('External Portal') },
            ].filter(sub => hasPermission('doubt_mgmt', sub.id))
        },
        { id: 'grievance_mgmt', icon: MessageSquare, label: 'Grievance Management', active: activeTab === 'Grievance Management', onClick: () => setActiveTab('Grievance Management') },
        { id: 'student_activity', icon: GraduationCap, label: 'Student Activity', active: activeTab === 'Student Activity', onClick: () => setActiveTab('Student Activity') },
        { id: 'teacher_activity', icon: UserCheck, label: 'Teacher Activity', active: activeTab === 'Teacher Activity', onClick: () => setActiveTab('Teacher Activity') },
        { id: 'teacher_referral', icon: UserPlus, label: 'Teacher Referral', badge: inProgressReferralCount > 0 ? inProgressReferralCount : null, active: activeTab === 'Teacher Referral', onClick: () => setActiveTab('Teacher Referral') },
        { id: 'mentorship_conversion', icon: ArrowRightLeft, label: 'Mentorship & Conversion', active: activeTab === 'Mentorship & Conversion', onClick: () => setActiveTab('Mentorship & Conversion') },
        { id: 'class_feedback', icon: Star, label: 'Class Feedback', active: activeTab === 'Class Feedback', onClick: () => setActiveTab('Class Feedback') },
        { id: 'student_attendance', icon: Calendar, label: 'Student Attendance', active: activeTab === 'Student Attendance', onClick: () => setActiveTab('Student Attendance') },
        {
            id: 'content_mgmt', icon: Layers, label: 'Content Management', active: activeTab.startsWith('Content') || ['Library', 'Mind Maps', 'Solution To Dpp Rpp', 'Notice', 'Live Class', 'Video Management', 'Pen Paper Test', 'Homework', 'Nexus Hub', 'Banner', 'Seminar', 'Test Shift', 'Guide'].includes(activeTab),
            subItems: [
                { id: 'library', label: 'Library', active: activeTab === 'Library', onClick: () => setActiveTab('Library') },
                { id: 'mind_maps', label: 'Mind Maps', icon: Network, active: activeTab === 'Mind Maps', onClick: () => setActiveTab('Mind Maps') },
                { id: 'solution_dpp_rpp', label: 'Solution To Dpp Rpp', active: activeTab === 'Solution To Dpp Rpp', onClick: () => setActiveTab('Solution To Dpp Rpp') },
                { id: 'notice', label: 'Notice', active: activeTab === 'Notice', onClick: () => setActiveTab('Notice') },
                { id: 'live_class', label: 'Live Class', active: activeTab === 'Live Class', onClick: () => setActiveTab('Live Class') },
                { id: 'video_mgmt', label: 'Video Management', active: activeTab === 'Video Management', onClick: () => setActiveTab('Video Management') },
                { id: 'pen_paper_test', label: 'Pen Paper Test', active: activeTab === 'Pen Paper Test', onClick: () => setActiveTab('Pen Paper Test') },
                { id: 'homework', label: 'Homework', active: activeTab === 'Homework', onClick: () => setActiveTab('Homework') },
                { id: 'nexus_hub', label: 'Nexus Hub', icon: Compass, active: activeTab === 'Nexus Hub', onClick: () => setActiveTab('Nexus Hub') },
                { id: 'banner', label: 'Banner', icon: Image, active: activeTab === 'Banner', onClick: () => setActiveTab('Banner') },
                { id: 'seminar', label: 'Seminar', icon: CircleDot, active: activeTab === 'Seminar', onClick: () => setActiveTab('Seminar') },
                { id: 'test_shift', label: 'Test Shift', icon: CircleDot, active: activeTab === 'Test Shift', onClick: () => setActiveTab('Test Shift') },
                { id: 'guide', label: 'Guide', icon: CircleDot, active: activeTab === 'Guide', onClick: () => setActiveTab('Guide') },
            ].filter(sub => hasPermission('content_mgmt', sub.id))
        },
        {
            id: 'admin_mgmt', icon: ShieldCheck, label: 'Admin Management', active: activeTab.startsWith('Admin') || activeTab === 'Center Admin Management' || activeTab === 'Head Office Admin',
            subItems: [
                { id: 'admin_system', label: 'System', active: activeTab === 'Admin System', onClick: () => setActiveTab('Admin System') },
                { id: 'admin_student', label: 'Student', active: activeTab === 'Admin Student', onClick: () => setActiveTab('Admin Student') },
                { id: 'admin_teacher', label: 'Teacher', active: activeTab === 'Admin Teacher', onClick: () => setActiveTab('Admin Teacher') },
                { id: 'admin_parent', label: 'Parent', active: activeTab === 'Admin Parent', onClick: () => setActiveTab('Admin Parent') },
                { id: 'center_admin_mgmt', label: 'Center Admin Management', active: activeTab === 'Center Admin Management', onClick: () => setActiveTab('Center Admin Management') },
                { id: 'head_office_admin', label: 'Head Office Admin', active: activeTab === 'Head Office Admin', onClick: () => setActiveTab('Head Office Admin') },
                {
                    id: 'admin_master_data',
                    label: 'Master Data',
                    active: activeTab === 'Admin Master Data',
                    onClick: () => setActiveTab('Admin Master Data'),
                    subItems: [
                        { label: 'Section Management', active: activeTab === 'Admin Master Data' && masterSubTab === 'Section Management', onClick: () => { setActiveTab('Admin Master Data'); setMasterSubTab('Section Management'); } },
                        { label: 'Subject', active: activeTab === 'Admin Master Data' && masterSubTab === 'Subject', onClick: () => { setActiveTab('Admin Master Data'); setMasterSubTab('Subject'); } },
                        { label: 'Class', active: activeTab === 'Admin Master Data' && masterSubTab === 'Class', onClick: () => { setActiveTab('Admin Master Data'); setMasterSubTab('Class'); } },
                        { label: 'Chapter', active: activeTab === 'Admin Master Data' && masterSubTab === 'Chapter', onClick: () => { setActiveTab('Admin Master Data'); setMasterSubTab('Chapter'); } },
                        { label: 'Topic', active: activeTab === 'Admin Master Data' && masterSubTab === 'Topic', onClick: () => { setActiveTab('Admin Master Data'); setMasterSubTab('Topic'); } },
                        { label: 'SubTopic', active: activeTab === 'Admin Master Data' && masterSubTab === 'SubTopic', onClick: () => { setActiveTab('Admin Master Data'); setMasterSubTab('SubTopic'); } },
                        { label: 'Session', active: activeTab === 'Admin Master Data' && masterSubTab === 'Session', onClick: () => { setActiveTab('Admin Master Data'); setMasterSubTab('Session'); } },
                        { label: 'Target Exam', active: activeTab === 'Admin Master Data' && masterSubTab === 'Target Exam', onClick: () => { setActiveTab('Admin Master Data'); setMasterSubTab('Target Exam'); } },
                        { label: 'Exam Type', active: activeTab === 'Admin Master Data' && masterSubTab === 'Exam Type', onClick: () => { setActiveTab('Admin Master Data'); setMasterSubTab('Exam Type'); } },
                        { label: 'Exam Details', active: activeTab === 'Admin Master Data' && masterSubTab === 'Exam Details', onClick: () => { setActiveTab('Admin Master Data'); setMasterSubTab('Exam Details'); } },
                        { label: 'Partial Marks', active: activeTab === 'Admin Master Data' && masterSubTab === 'Partial Marks', onClick: () => { setActiveTab('Admin Master Data'); setMasterSubTab('Partial Marks'); } },
                        { label: 'Question Images', active: activeTab === 'Admin Master Data' && masterSubTab === 'Image', onClick: () => { setActiveTab('Admin Master Data'); setMasterSubTab('Image'); } },
                        { label: 'Psychometric Traits', active: activeTab === 'Admin Master Data' && masterSubTab === 'Psychometric Traits', onClick: () => { setActiveTab('Admin Master Data'); setMasterSubTab('Psychometric Traits'); } },
                        { label: 'Psychometric Questions', active: activeTab === 'Admin Master Data' && masterSubTab === 'Psychometric Questions', onClick: () => { setActiveTab('Admin Master Data'); setMasterSubTab('Psychometric Questions'); } },
                        { label: 'Mistake Reason', active: activeTab === 'Admin Master Data' && masterSubTab === 'Mistake Reason', onClick: () => { setActiveTab('Admin Master Data'); setMasterSubTab('Mistake Reason'); } },
                        { label: 'Chapter Test Settings', active: activeTab === 'Admin Master Data' && masterSubTab === 'Chapter Test Settings', onClick: () => { setActiveTab('Admin Master Data'); setMasterSubTab('Chapter Test Settings'); } },
                    ]
                },
                { id: 'settings', label: 'Settings', active: activeTab === 'Settings', onClick: () => setActiveTab('Settings') },
            ].filter(sub => {
                if (sub.id === 'center_admin_mgmt' || sub.id === 'head_office_admin') return true;
                return hasPermission('admin_mgmt', sub.id);
            })
        },
        { id: 'profile', icon: User, label: 'Profile', active: activeTab === 'Profile', onClick: () => setActiveTab('Profile') },
    ].filter(item => {
        // Essential tabs
        if (['dashboard', 'profile'].includes(item.id)) return true;

        // Strict exclusion for ERP users from administrative modules
        if (['student', 'teacher', 'parent'].includes(user?.user_type)) {
            if (['admin_mgmt', 'centre_mgmt', 'package_mgmt', 'test_mgmt', 'content_mgmt'].includes(item.id)) return false;
        }

        return hasPermission(item.id);
    }), [activeTab, masterSubTab, user?.permissions, user?.user_type, unassignedDoubtCount, inProgressReferralCount]);

    const [visitedTabs, setVisitedTabs] = useState(['Dashboard']);

    useEffect(() => {
        if (!visitedTabs.includes(activeTab)) {
            setVisitedTabs(prev => [...prev, activeTab]);
        }
    }, [activeTab, visitedTabs]);

    const renderPage = (tabName) => {
        switch (tabName) {
            case 'Dashboard':
                return (
                    <DashboardOverview
                        isDarkMode={isDarkMode}
                        syncERP={syncERP}
                        isERPLoading={isERPLoading}
                        erpLoaded={erpLoaded}
                        erpStudentsCount={scopedStudents.length}
                        erpCentresCount={scopedCentres.length}
                        dashboardStats={dashboardStats}
                        setActiveTab={setActiveTab}
                        currentUser={user}
                        userAssignedCentres={userAssignedCentres}
                        hasPermission={hasPermission}
                        onNavigateMaster={(subTab) => {
                            setActiveTab('Admin Master Data');
                            setMasterSubTab(subTab);
                        }}
                    />
                );
            case 'Section Management':
                return (
                    <MasterDataManagement
                        activeSubTab="Section Management"
                        setActiveSubTab={setMasterSubTab}
                        onNavigate={setActiveTab}
                    />
                );
            case 'Create User':
                return isSuperAdmin ? <CreateUserPage onBack={() => setActiveTab('Admin System')} /> : null;
            case 'Admin System':
                const tabTitle = tabName.split(' ')[1];
                return (
                    <div className="space-y-8">
                        <div className={`p-10 rounded-[5px] border shadow-xl ${isDarkMode ? 'bg-[#10141D] border-white/5' : 'bg-slate-100 border-slate-200 shadow-slate-200/50'}`}>
                            <div className="flex flex-col md:flex-row justify-between items-start md:items-center gap-4 mb-8">
                                <div>
                                    <h2 className="text-3xl font-black tracking-tight mb-2 uppercase"><span className="text-orange-500">{tabTitle}</span> Management</h2>
                                    <p className={`text-sm font-medium ${isDarkMode ? 'text-slate-400' : 'text-slate-500'}`}>Manage {tabTitle.toLowerCase()} level access and configurations.</p>
                                </div>
                                {tabName === 'Admin System' && (
                                    <button onClick={() => setIsCreateModalOpen(true)} className="px-6 py-3 bg-orange-600 hover:bg-orange-700 text-white rounded-[5px] font-bold flex items-center gap-2 transition-all shadow-lg shadow-orange-600/20 active:scale-95">
                                        <Plus size={20} strokeWidth={3} />
                                        <span>Add New User</span>
                                    </button>
                                )}
                            </div>
                            <UserManagementTable
                                users={usersList}
                                isDarkMode={isDarkMode}
                                isLoading={isUsersLoading}
                                onToggleStatus={handleToggleStatus}
                                onResetPassword={(admin) => { setSelectedUserForPass(admin); setPasswordModalOpen(true); }}
                                onEditPermissions={(admin) => { setSelectedUserForEdit(admin); setEditModalOpen(true); }}
                                onDelete={handleDeleteUser}
                                currentUserId={user?.id}
                                isActionLoading={isActionLoading}
                            />
                        </div>
                        <LoginHistory
                            loginHistory={loginHistory}
                            isDarkMode={isDarkMode}
                            isLoading={isHistoryLoading}
                        />
                    </div>
                );
            case 'Admin Student':
                return <StudentRegistry studentsData={scopedStudents} isERPLoading={isERPLoading} />;
            case 'Admin Teacher':
                return <TeacherRegistry teachersData={erpTeachers} isERPLoading={isERPLoading} />;
            case 'Admin Parent':
                return <div className="p-20 text-center opacity-30 italic font-black uppercase tracking-widest">Parent Registry Coming Soon...</div>;
            case 'Center Admin Management':
                return <CenterAdminManagement />;
            case 'Head Office Admin':
                return <HeadOfficeAdminManagement />;
            case 'Centre Management':
                return <CentreRegistry centresData={scopedCentres} isERPLoading={isERPLoading} />;
            case 'Admin Master Data':
                return (
                    <MasterDataManagement
                        activeSubTab={masterSubTab}
                        setActiveSubTab={setMasterSubTab}
                        onNavigate={setActiveTab}
                        onBack={previousTab ? () => { setActiveTab(previousTab); setPreviousTab(null); } : null}
                    />
                );
            case 'OMR Result Generate':
                return <OMRResultGenerate />;
            case 'OMR Result':
                return <OMRResult />;
            case 'Question Bank':
                return <QuestionBank onNavigate={(tab, subTab) => {
                    setPreviousTab(activeTab);
                    setActiveTab(tab);
                    if (subTab) setMasterSubTab(subTab);
                }} />;
            case 'Test Create':
                return <TestCreate isOMR={false} />;
            case 'OMR Test Create':
                return <TestCreate isOMR={true} />;
            case 'Test Allotment':
                return <TestAllotment isOMR={false} />;
            case 'OMR Test Allotment':
                return <TestAllotment isOMR={true} />;
            case 'Test Responses':
                return <TestResponses isOMR={false} />;
            case 'OMR Test Responses':
                return <TestResponses isOMR={true} />;
            case 'Merge Test Result':
                return <MergeTestResult isOMR={false} />;
            case 'OMR Merge Test Result':
                return <MergeTestResult isOMR={true} />;
            case 'Test Result':
                return <TestResult isOMR={false} />;
            case 'OMR Test Result':
                return <TestResult isOMR={true} />;
            case 'Chapter Test Results':
                return <ChapterTestResultsAdmin isDarkMode={isDarkMode} />;
            case 'Student Reviews':
                return <StudentReviews isOMR={false} />;
            case 'OMR Student Reviews':
                return <StudentReviews isOMR={true} />;
            case 'Psychometric Test':
                return <PsychometricResponses />;
            case 'Create Package':
                return <PackageRegistry />;
            case 'Add Test':
                return <PackageAddTest />;
            case 'Add Course':
                return <PackageAddCourse />;
            case 'Package Allotment':
                return <PackageAllotment />;
            case 'Test Analysis':
                return <PackageTestAnalysis />;
            case 'Internal Portal':
            case 'Assign Doubt':
                return <AssignDoubt />;
            case 'External Portal':
                return <ExternalPortal />;
            case 'Solve Doubt':
                return <SolveDoubt />;
            case 'Grievance Management':
                return <GrievanceManagement />;
            case 'Student Activity':
                return <StudentActivity studentsData={scopedStudents} isERPLoading={isERPLoading} isDarkMode={isDarkMode} onRefresh={() => syncERP(true)} />;
            case 'Teacher Activity':
                return <TeacherActivity teachersData={erpTeachers} isERPLoading={isERPLoading} isDarkMode={isDarkMode} onRefresh={() => syncERP(false)} />;
            case 'Teacher Referral':
                return <ReferralsCollectedTab isAdminView={true} />;
            case 'Mentorship & Conversion':
                return <MentorshipConversionTab isAdminView={true} />;
            case 'Library':
                return <LibraryRegistry />;
            case 'Mind Maps':
                return <MindMapRegistry />;
            case 'Solution To Dpp Rpp':
                return <SolutionRegistry />;
            case 'Notice':
                return <NoticeRegistry />;
            case 'Live Class':
                return <LiveClassRegistry />;
            case 'Video Management':
                return <VideoRegistry />;
            case 'Pen Paper Test':
                return <PenPaperTestRegistry />;
            case 'Homework':
                return <HomeworkRegistry />;
            case 'Banner':
                return <BannerRegistry />;
            case 'Seminar':
                return <SeminarRegistry />;
            case 'Test Shift':
                return <TestShiftRegistry />;
            case 'Guide':
                return <GuideRegistry />;
            case 'Nexus Hub':
                return <CommunityRegistry />;
            case 'Profile':
                return (
                    <ProfilePage
                        user={user}
                        isDarkMode={isDarkMode}
                        isUploading={isUploading}
                        successMessage={successMessage}
                        onUpdateProfile={handleUpdateProfile}
                        onUpdateImage={async (file) => {
                            const fd = new FormData(); fd.append('profile_image', file);
                            setIsUploading(true); try { await updateProfile(fd); } finally { setIsUploading(false); }
                        }}
                        onClearImage={async () => {
                            const fd = new FormData(); fd.append('profile_image', '');
                            setIsUploading(true); try { await updateProfile(fd); } finally { setIsUploading(false); }
                        }}
                    />
                );
            case 'Settings':
                return <SettingsPage isDarkMode={isDarkMode} />;
            case 'Class Feedback':
                return <ClassFeedbackManagement />;
            case 'Student Attendance':
                return <StudentAttendancePage />;
            default:
                return (
                    <div className="flex flex-col items-center justify-center min-h-[400px] text-center">
                        <div className={`p-6 rounded-[5px] mb-6 ${isDarkMode ? 'bg-white/5' : 'bg-slate-100'}`}>
                            <div className="text-orange-500"><Plus size={48} /></div>
                        </div>
                        <h2 className="text-3xl font-black uppercase tracking-tight mb-2">UNDER <span className="text-orange-500">DEVELOPMENT</span></h2>
                        <p className={`text-sm font-medium opacity-60 ${isDarkMode ? 'text-slate-400' : 'text-slate-600'}`}>We are working hard to bring the {tabName} view to life very soon.</p>
                    </div>
                );
        }
    };

    const renderContent = () => {
        // Essential tabs that should always stay mounted once visited
        const persistentTabs = [
            'Dashboard', 'Question Bank', 'Test Create', 'Admin Master Data',
            'Centre Management', 'Admin Student', 'Test Allotment', 'Test Responses',
            'Merge Test Result', 'Test Result', 'Psychometric Test', 'Profile', 'Settings', 'Internal Portal', 'External Portal', 'Assign Doubt', 'Solve Doubt', 'Library', 'Solution To Dpp Rpp', 'Notice', 'Live Class', 'Video Management', 'Pen Paper Test', 'Homework', 'Class Feedback', 'Student Attendance',
            'Student Activity', 'Community', 'Banner', 'Seminar', 'Test Shift', 'Guide',
            'OMR Test Create', 'OMR Test Allotment', 'OMR Test Responses', 'OMR Merge Test Result', 'OMR Test Result'
        ];

        return (
            <div className="relative min-h-screen">
                {visitedTabs.map(tab => {
                    const isPersistent = persistentTabs.includes(tab);
                    const isActive = activeTab === tab;

                    if (!isActive && !isPersistent) return null;

                    return (
                        <div
                            key={tab}
                            className={`${isActive ? 'block' : 'hidden'} transition-all`}
                        >
                            <Suspense
                                fallback={
                                    <div className="flex flex-col items-center justify-center py-24 gap-3">
                                        <div className="w-8 h-8 border-4 border-orange-500/20 border-t-orange-500 rounded-full animate-spin" />
                                        <span className={`text-xs font-bold uppercase tracking-widest ${isDarkMode ? 'text-slate-400' : 'text-slate-500'}`}>
                                            Loading module...
                                        </span>
                                    </div>
                                }
                            >
                                {renderPage(tab)}
                            </Suspense>
                        </div>
                    );
                })}
            </div>
        );
    };

    return (
        <>
            <PortalLayout
                sidebarItems={sidebarItems}
                title={isSuperAdmin ? "Super Admin Dashboard" : "Admin Dashboard"}
                subtitle={activeTab === 'Dashboard' ? "Manage your application content and users" : `System Administration > ${activeTab}`}
                headerActions={null}
            >
                {successMessage && (
                    <div className="fixed top-24 left-1/2 -translate-x-1/2 z-100 animate-in slide-in-from-top duration-500">
                        <div className="flex items-center gap-3 px-6 py-3 bg-emerald-500 text-white rounded-[5px] shadow-2xl shadow-emerald-500/20 font-black uppercase tracking-widest text-[10px]">
                            <CheckCircle size={14} strokeWidth={3} /> {successMessage}
                        </div>
                    </div>
                )}

                <ErrorBoundary>
                    {renderContent()}
                </ErrorBoundary>
            </PortalLayout>

            {/* Create User Modal */}
            {isCreateModalOpen && (
                <div className="fixed inset-0 z-9999 flex items-start justify-center p-4 pt-10">
                    <div className="fixed inset-0 bg-black/80 backdrop-blur-md" onClick={() => setIsCreateModalOpen(false)} />
                    <div className="relative w-full max-w-6xl max-h-[95vh] overflow-y-auto overscroll-contain">
                        <CreateUserPage onBack={() => setIsCreateModalOpen(false)} />
                    </div>
                </div>
            )}

            {/* Other Modals */}
            <PasswordResetModal
                user={selectedUserForPass}
                isDarkMode={isDarkMode}
                isOpen={passwordModalOpen}
                onClose={() => { setPasswordModalOpen(false); setSelectedUserForPass(null); }}
                onReset={handleResetPassword}
                isActionLoading={isActionLoading}
            />

            {editModalOpen && selectedUserForEdit && (
                <EditUserModal
                    user={selectedUserForEdit}
                    onClose={() => { setEditModalOpen(false); setSelectedUserForEdit(null); }}
                    onUpdate={(updated) => {
                        if (updated._shouldRemove) setUsersList(prev => prev.filter(u => u.id !== updated.id));
                        else setUsersList(prev => prev.map(u => u.id === updated.id ? updated : u));
                        setSuccessMessage("User updated successfully!");
                        setTimeout(() => setSuccessMessage(''), 3000);
                    }}
                />
            )}

            <DeleteUserModal
                user={selectedUserForDelete}
                isDarkMode={isDarkMode}
                isOpen={deleteModalOpen}
                onClose={() => setDeleteModalOpen(false)}
                onConfirm={confirmDeleteUser}
                isActionLoading={isActionLoading}
            />
        </>
    );
};

export default SystemDashboard;
