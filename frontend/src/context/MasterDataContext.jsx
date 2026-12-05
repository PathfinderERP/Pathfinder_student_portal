import React, { createContext, useState, useCallback, useContext, useRef, useEffect } from 'react';
import axios from 'axios';
import { useAuth } from './AuthContext';

const MasterDataContext = createContext();
const MASTER_DATA_CACHE_KEY = 'masterDataContextCache_v1';
const MASTER_DATA_CACHE_TTL = 2 * 60 * 60 * 1000; // 2 hours

const readLocalMasterCache = () => {
    try {
        const raw = localStorage.getItem(MASTER_DATA_CACHE_KEY);
        if (!raw) return null;
        const parsed = JSON.parse(raw);
        if (!parsed || !parsed.timestamp || !parsed.data) return null;
        if (Date.now() - parsed.timestamp > MASTER_DATA_CACHE_TTL) return null;
        return parsed.data;
    } catch (_) {
        return null;
    }
};

export const useMasterData = () => {
    const context = useContext(MasterDataContext);
    if (!context) {
        throw new Error('useMasterData must be used within MasterDataProvider');
    }
    return context;
};

export const MasterDataProvider = ({ children }) => {
    const { getApiUrl, token, loading: authLoading } = useAuth();
    const initialCached = readLocalMasterCache();

    // Cache state (hydrated synchronously from localStorage when fresh)
    const [sessions, setSessions] = useState(() => initialCached?.sessions || []);
    const [classes, setClasses] = useState(() => initialCached?.classes || []);
    const [subjects, setSubjects] = useState(() => initialCached?.subjects || []);
    const [examTypes, setExamTypes] = useState(() => initialCached?.examTypes || []);
    const [targetExams, setTargetExams] = useState(() => initialCached?.targetExams || []);
    const [chapters, setChapters] = useState(() => initialCached?.chapters || []);
    const [topics, setTopics] = useState(() => initialCached?.topics || []);
    const [sections, setSections] = useState(() => initialCached?.sections || []);

    const [isLoading, setIsLoading] = useState(false);
    const [isCached, setIsCached] = useState(() => Boolean(initialCached));
    const [error, setError] = useState(null);
    const inFlightRef = useRef(null);

    const extract = (res) => {
        const data = res?.data;
        if (!data) return [];
        if (Array.isArray(data)) return data;
        return data.results || data.sections || data.chapters || data.topics || [];
    };

    const fetchMasterData = useCallback(async (forceRefresh = false) => {
        // Return cached data if available and not forcing refresh
        if (isCached && !forceRefresh) {
            return {
                sessions,
                classes,
                subjects,
                examTypes,
                targetExams,
                chapters,
                topics,
                sections
            };
        }

        if (!forceRefresh) {
            const localData = readLocalMasterCache();
            if (localData) {
                setSessions(localData.sessions || []);
                setClasses(localData.classes || []);
                setSubjects(localData.subjects || []);
                setExamTypes(localData.examTypes || []);
                setTargetExams(localData.targetExams || []);
                setChapters(localData.chapters || []);
                setTopics(localData.topics || []);
                setSections(localData.sections || []);
                setIsCached(true);
                return localData;
            }
        }

        if (authLoading) return null;
        if (!token) return null;
        if (inFlightRef.current && !forceRefresh) return inFlightRef.current;

        const runFetch = async () => {
            setIsLoading(true);
            setError(null);

            try {
                const apiUrl = getApiUrl();
                const config = {
                    headers: { 'Authorization': `Bearer ${token}` },
                    params: forceRefresh ? { refresh: 'true' } : {}
                };

                // Fetch all master data in parallel
                const [sessRes, classRes, subRes, etRes, teRes, secRes, chapRes, topRes] = await Promise.all([
                    axios.get(`${apiUrl}/api/master-data/sessions/`, config),
                    axios.get(`${apiUrl}/api/master-data/classes/`, config),
                    axios.get(`${apiUrl}/api/master-data/subjects/`, config),
                    axios.get(`${apiUrl}/api/master-data/exam-types/`, config),
                    axios.get(`${apiUrl}/api/master-data/target-exams/`, config),
                    axios.get(`${apiUrl}/api/master-data/master-sections/`, config),
                    axios.get(`${apiUrl}/api/master-data/chapters/`, config),
                    axios.get(`${apiUrl}/api/master-data/topics/`, config)
                ]);

                const extractedSessions = extract(sessRes).filter(s => s.is_active);
                const extractedClasses = extract(classRes);
                const extractedSubjects = extract(subRes);
                const extractedExamTypes = extract(etRes);
                const extractedTargetExams = extract(teRes);
                const extractedChapters = extract(chapRes);
                const extractedTopics = extract(topRes);
                const extractedSections = extract(secRes);

                const payload = {
                    sessions: extractedSessions,
                    classes: extractedClasses,
                    subjects: extractedSubjects,
                    examTypes: extractedExamTypes,
                    targetExams: extractedTargetExams,
                    chapters: extractedChapters,
                    topics: extractedTopics,
                    sections: extractedSections
                };

                // Update state
                setSessions(extractedSessions);
                setClasses(extractedClasses);
                setSubjects(extractedSubjects);
                setExamTypes(extractedExamTypes);
                setTargetExams(extractedTargetExams);
                setChapters(extractedChapters);
                setTopics(extractedTopics);
                setSections(extractedSections);

                // Mark as cached
                setIsCached(true);

                try {
                    localStorage.setItem(MASTER_DATA_CACHE_KEY, JSON.stringify({
                        timestamp: Date.now(),
                        data: payload
                    }));
                } catch (_) {
                    // Non-blocking if quota exceeded
                }

                return payload;
            } catch (err) {
                console.error('Failed to fetch master data', err);
                setError(err.message);
                return null;
            } finally {
                setIsLoading(false);
                inFlightRef.current = null;
            }
        };

        inFlightRef.current = runFetch();
        return inFlightRef.current;
    }, [getApiUrl, token, authLoading, isCached, sessions, classes, subjects, examTypes, targetExams, chapters, topics, sections]);

    const clearCache = useCallback(() => {
        setSessions([]);
        setClasses([]);
        setSubjects([]);
        setExamTypes([]);
        setTargetExams([]);
        setChapters([]);
        setTopics([]);
        setSections([]);
        setIsCached(false);
        setError(null);
        try {
            localStorage.removeItem(MASTER_DATA_CACHE_KEY);
        } catch (_) {
            // Ignore storage errors
        }
    }, []);

    useEffect(() => {
        const onMasterDataUpdated = () => {
            try {
                localStorage.removeItem(MASTER_DATA_CACHE_KEY);
            } catch (_) {
                // Ignore
            }
            setIsCached(false);
        };
        window.addEventListener('master-data-updated', onMasterDataUpdated);
        window.addEventListener('master_data_updated', onMasterDataUpdated);
        return () => {
            window.removeEventListener('master-data-updated', onMasterDataUpdated);
            window.removeEventListener('master_data_updated', onMasterDataUpdated);
        };
    }, []);

    const value = {
        // Data
        sessions,
        classes,
        subjects,
        examTypes,
        targetExams,
        chapters,
        topics,
        sections,
        
        // Status
        isLoading,
        isCached,
        error,
        
        // Methods
        fetchMasterData,
        clearCache
    };

    return (
        <MasterDataContext.Provider value={value}>
            {children}
        </MasterDataContext.Provider>
    );
};
