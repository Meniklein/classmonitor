import './style.css';
import { setupTheme } from './theme.js';
import { setupAuth } from './auth.js';
import { setupAttendance } from './attendance.js';
import { setupGrades } from './grades.js';
import { setupStudentCards } from './student-cards.js';
import { setupAnalytics } from './analytics.js';
import { setupManagement } from './management.js';
import { setupInvites } from './invites.js';
import { setupSchedule } from './schedule.js';
import { setupAppearance } from './appearance.js';
import { setupDemo } from './demo.js';
import { setupNavigation } from './navigation.js';

setupTheme();
setupAppearance();
setupAuth();
setupDemo();
setupAttendance();
setupGrades();
setupStudentCards();
setupAnalytics();
setupManagement();
setupInvites();
setupSchedule();
// Навигация кабинета — последней: она опирается на видимость карточек по ролям.
setupNavigation();
