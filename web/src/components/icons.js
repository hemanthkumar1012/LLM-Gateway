import {
  FiActivity, FiBarChart2, FiBell, FiCheckCircle, FiClock, FiCpu, FiGitBranch, FiHelpCircle, FiHome, FiKey, FiLayers,
  FiList, FiMap, FiMonitor, FiPenTool, FiPlay, FiRotateCcw, FiServer, FiSettings, FiShield, FiTool, FiUser, FiUsers, FiEye, FiPieChart,
} from 'react-icons/fi'

// One symbol for each page. The top bar and the Dashboard box use the same ones.
export const icons = {
  '/': FiHome, '/architecture': FiLayers, '/live': FiMap, '/agent': FiCpu, '/monitor': FiMonitor, '/results': FiCheckCircle, '/how': FiHelpCircle, '/privacy': FiShield,
  '/host': FiEye, '/console': FiBarChart2, '/console/reliability': FiActivity, '/console/requests': FiList, '/console/alerts': FiBell,
  '/console/design': FiPenTool, '/console/engineer': FiTool, '/console/replays': FiRotateCcw, '/console/playground': FiPlay,
  '/console/routes': FiGitBranch, '/console/providers': FiServer, '/console/keys': FiKey,
  '/console/account': FiUser, '/console/mine': FiPieChart, '/console/team': FiUsers, '/console/activity': FiClock, '/console/settings': FiSettings,
}
