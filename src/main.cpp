/*   Bridge Command 5.0 Ship Simulator
     Copyright (C) 2014 James Packer

     This program is free software; you can redistribute it and/or modify
     it under the terms of the GNU General Public License version 2 as
     published by the Free Software Foundation

     This program is distributed in the hope that it will be useful,
     but WITHOUT ANY WARRANTY; without even the implied warranty of
     MERCHANTABILITY Or FITNESS For A PARTICULAR PURPOSE.  See the
     GNU General Public License For more details.

     You should have received a copy of the GNU General Public License along
     with this program; if not, write to the Free Software Foundation, Inc.,
     51 Franklin Street, Fifth Floor, Boston, MA 02110-1301 USA. */

// main.cpp

#ifdef WITH_PROFILING
#include "iprof.hpp"
#else
#define IPROF(a) //intentionally empty placeholder
#endif

// Include the Irrlicht header
#include "irrlicht.h"
#include "DefaultEventReceiver.hpp"
#include "GUIMain.hpp"
#include "ScenarioDataStructure.hpp"
#include "SimulationModel.hpp"
#include "ScenarioChoice.hpp"
#include "MyEventReceiver.hpp"
#include "Network.hpp"
#include "IniFile.hpp"
#include "Constants.hpp"
#include "Lang.hpp"
#include "NMEA.hpp"
#include "Sound.hpp"
#include "ThrusterSerial.hpp"
#include "CanBus.hpp"
#include "Utilities.hpp"
#include "OperatingModeEnum.hpp"
#include "LoadingQuotes.hpp"
#include "Update.hpp"
#include "JoyStick.hpp"

#include <cstdlib> //For rand(), srand()
#include <vector>
#include <sstream>
#include <fstream> //To save to log
#include <asio.hpp> //To display hostname

#ifdef _WIN32
#define WIN32_LEAN_AND_MEAN
#include <windows.h> // For GetSystemMetrics
#include <direct.h> //for windows _mkdir
#include <shellapi.h>
#else
#include <sys/stat.h>
#endif // _WIN32

#include "VRInterface.hpp"
#include "profile.hpp"

#ifdef _WIN32
//From https://superkogito.github.io/blog/LoopMonitorsDetailsInCplusplus.html
// Structure that includes all screen hanldes and rectangles
struct cMonitorsVec
{
  std::vector<int>       iMonitors;
  std::vector<HMONITOR>  hMonitors;
  std::vector<HDC>       hdcMonitors;
  std::vector<RECT>      rcMonitors;

  static BOOL CALLBACK MonitorEnum(HMONITOR hMon, HDC hdc, LPRECT lprcMonitor, LPARAM pData)
  {
    cMonitorsVec* pThis = reinterpret_cast<cMonitorsVec*>(pData);

    pThis->hMonitors.push_back(hMon);
    pThis->hdcMonitors.push_back(hdc);
    pThis->rcMonitors.push_back(*lprcMonitor);
    pThis->iMonitors.push_back(pThis->hdcMonitors.size());
    return TRUE;
  }

  cMonitorsVec()
  {
    EnumDisplayMonitors(0, 0, MonitorEnum, (LPARAM)this);
  }
};
#endif // _WIN32


//Global definition for ini logger
namespace IniFile {
  irr::ILogger* irrlichtLogger = 0;
}

// Irrlicht Namespaces
//using namespace irr;

sJsMapping getJoystickSetup(std::string iniFilename, sJsConf& aJsConf) 
{
  sJsMapping jsMapping;

  //Conf
  aJsConf.portRangeMin = IniFile::iniFileTof32(iniFilename, "portLever_rangeMin");
  aJsConf.portRangeMax = IniFile::iniFileTof32(iniFilename, "portLever_rangeMax");
  aJsConf.portRangeCenter = IniFile::iniFileTof32(iniFilename, "portLever_rangeCenter");
  aJsConf.stbdRangeMin = IniFile::iniFileTof32(iniFilename, "stbdLever_rangeMin");
  aJsConf.stbdRangeMax = IniFile::iniFileTof32(iniFilename, "stbdLever_rangeMax");
  aJsConf.stbdRangeCenter = IniFile::iniFileTof32(iniFilename, "stbdLever_rangeCenter");
  aJsConf.rudderRangeMin = IniFile::iniFileTof32(iniFilename, "rudder_rangeMin");
  aJsConf.rudderRangeMax = IniFile::iniFileTof32(iniFilename, "rudder_rangeMax");
  aJsConf.rudderRangeCenter = IniFile::iniFileTof32(iniFilename, "rudder_rangeCenter");
  aJsConf.bowThrusterRangeMin = IniFile::iniFileTof32(iniFilename, "bowThrusterLever_rangeMin");
  aJsConf.bowThrusterRangeMax = IniFile::iniFileTof32(iniFilename, "bowThrusterLever_rangeMax");
  aJsConf.bowThrusterRangeCenter = IniFile::iniFileTof32(iniFilename, "bowThrusterLever_rangeCenter");
  aJsConf.sternThrusterRangeMin = IniFile::iniFileTof32(iniFilename, "sternThrusterLever_rangeMin");
  aJsConf.sternThrusterRangeMax = IniFile::iniFileTof32(iniFilename, "sternThrusterLever_rangeMax");
  aJsConf.sternThrusterRangeCenter = IniFile::iniFileTof32(iniFilename, "sternThrusterLever_rangeCenter");
  aJsConf.invertPort = (1 == IniFile::iniFileTou32(iniFilename, "invert_port")) ? true : false;
  aJsConf.invertStbd = (1 == IniFile::iniFileTou32(iniFilename, "invert_stbd")) ? true : false;
  aJsConf.invertRudder = (1 == IniFile::iniFileTou32(iniFilename, "invert_rudder")) ? true : false;
  aJsConf.invertBowThruster = (1 == IniFile::iniFileTou32(iniFilename, "invert_bowThruster")) ? true : false;
  aJsConf.invertSternThruster = (1 == IniFile::iniFileTou32(iniFilename, "invert_sternThruster")) ? true : false;
  aJsConf.eventId = IniFile::iniFileToString(iniFilename, "rpi_event_id");


  //Axis
  //Port
  jsMapping.entry[AXIS_PORT].type = AXIS;
  jsMapping.entry[AXIS_PORT].channel = IniFile::iniFileTou32(iniFilename, "portLever_channel")-1;
  jsMapping.entry[AXIS_PORT].jsNumber = IniFile::iniFileTou32(iniFilename, "port_js_number");
  //Rudder
  jsMapping.entry[AXIS_RUDDER].type = AXIS;
  jsMapping.entry[AXIS_RUDDER].channel = IniFile::iniFileTou32(iniFilename, "rudder_channel")-1;
  jsMapping.entry[AXIS_RUDDER].jsNumber = IniFile::iniFileTou32(iniFilename, "rudder_js_number");
  //Stbd
  jsMapping.entry[AXIS_STBD].type = AXIS;
  jsMapping.entry[AXIS_STBD].channel = IniFile::iniFileTou32(iniFilename, "stbdLever_channel")-1;
  jsMapping.entry[AXIS_STBD].jsNumber = IniFile::iniFileTou32(iniFilename, "stbd_js_number");
  //Bow thruster
  jsMapping.entry[AXIS_BOW_THRUSTER].type = AXIS;
  jsMapping.entry[AXIS_BOW_THRUSTER].channel = IniFile::iniFileTou32(iniFilename, "bowThrusterLever_channel")-1;
  jsMapping.entry[AXIS_BOW_THRUSTER].jsNumber = IniFile::iniFileTou32(iniFilename, "bowThruster_js_number");
  //Stern thruster
  jsMapping.entry[AXIS_STERN_THRUSTER].type = AXIS;
  jsMapping.entry[AXIS_STERN_THRUSTER].channel = IniFile::iniFileTou32(iniFilename, "sternThrusterLever_channel")-1;
  jsMapping.entry[AXIS_STERN_THRUSTER].jsNumber = IniFile::iniFileTou32(iniFilename, "sternThruster_js_number");

  //POV
  //jsMapping.pov

  //Buttons
  //Horn
  jsMapping.entry[BUTTON_HORN].type = BUTTON;
  jsMapping.entry[BUTTON_HORN].channel = IniFile::iniFileTou32(iniFilename, "horn_button")-1;
  jsMapping.entry[BUTTON_HORN].jsNumber = IniFile::iniFileTou32(iniFilename, "horn_js_number");
  //
  jsMapping.entry[BUTTON_CHANGE_VIEW].type = BUTTON;
  jsMapping.entry[BUTTON_CHANGE_VIEW].channel = IniFile::iniFileTou32(iniFilename, "change_view_button") - 1;
  jsMapping.entry[BUTTON_CHANGE_VIEW].jsNumber = IniFile::iniFileTou32(iniFilename, "change_view_js_number");

  jsMapping.entry[BUTTON_CHANGE_LOCK_VIEW].type = BUTTON;
  jsMapping.entry[BUTTON_CHANGE_LOCK_VIEW].channel = IniFile::iniFileTou32(iniFilename, "change_and_lock_view_button") - 1;
  jsMapping.entry[BUTTON_CHANGE_LOCK_VIEW].jsNumber = IniFile::iniFileTou32(iniFilename, "change_and_lock_view_js_number");

  jsMapping.entry[BUTTON_STEP_LEFT].type = BUTTON;
  jsMapping.entry[BUTTON_STEP_LEFT].channel = IniFile::iniFileTou32(iniFilename, "look_step_left_button") - 1;
  jsMapping.entry[BUTTON_STEP_LEFT].jsNumber = IniFile::iniFileTou32(iniFilename, "look_step_left_js_number");

  jsMapping.entry[BUTTON_STEP_RIGHT].type = BUTTON;
  jsMapping.entry[BUTTON_STEP_RIGHT].channel = IniFile::iniFileTou32(iniFilename, "look_step_right_button") - 1;
  jsMapping.entry[BUTTON_STEP_RIGHT].jsNumber = IniFile::iniFileTou32(iniFilename, "look_step_right_js_number");

  jsMapping.entry[BUTTON_BEARING_ON].type = BUTTON;
  jsMapping.entry[BUTTON_BEARING_ON].channel = IniFile::iniFileTou32(iniFilename, "bearing_on_button") - 1;
  jsMapping.entry[BUTTON_BEARING_ON].jsNumber = IniFile::iniFileTou32(iniFilename, "bearing_on_js_number");

  jsMapping.entry[BUTTON_BEARING_OFF].type = BUTTON;
  jsMapping.entry[BUTTON_BEARING_OFF].channel = IniFile::iniFileTou32(iniFilename, "bearing_off_button") - 1;
  jsMapping.entry[BUTTON_BEARING_OFF].jsNumber = IniFile::iniFileTou32(iniFilename, "bearing_off_js_number");

  jsMapping.entry[BUTTON_ZOOM_ON].type = BUTTON;
  jsMapping.entry[BUTTON_ZOOM_ON].channel = IniFile::iniFileTou32(iniFilename, "zoom_on_button") - 1;
  jsMapping.entry[BUTTON_ZOOM_ON].jsNumber = IniFile::iniFileTou32(iniFilename, "zoom_on_js_number");

  jsMapping.entry[BUTTON_ZOOM_OFF].type = BUTTON;
  jsMapping.entry[BUTTON_ZOOM_OFF].channel = IniFile::iniFileTou32(iniFilename, "zoom_off_button") - 1;
  jsMapping.entry[BUTTON_ZOOM_OFF].jsNumber = IniFile::iniFileTou32(iniFilename, "zoom_off_js_number");

  jsMapping.entry[BUTTON_LOOK_LEFT].type = BUTTON;
  jsMapping.entry[BUTTON_LOOK_LEFT].channel = IniFile::iniFileTou32(iniFilename, "look_left_button") - 1;
  jsMapping.entry[BUTTON_LOOK_LEFT].jsNumber = IniFile::iniFileTou32(iniFilename, "look_left_js_number");

  jsMapping.entry[BUTTON_LOOK_RIGHT].type = BUTTON;
  jsMapping.entry[BUTTON_LOOK_RIGHT].channel = IniFile::iniFileTou32(iniFilename, "look_right_button") - 1;
  jsMapping.entry[BUTTON_LOOK_RIGHT].jsNumber = IniFile::iniFileTou32(iniFilename, "look_right_js_number");

  jsMapping.entry[BUTTON_LOOK_UP].type = BUTTON;
  jsMapping.entry[BUTTON_LOOK_UP].channel = IniFile::iniFileTou32(iniFilename, "look_up_button") - 1;
  jsMapping.entry[BUTTON_LOOK_UP].jsNumber = IniFile::iniFileTou32(iniFilename, "look_up_js_number");

  jsMapping.entry[BUTTON_LOOK_DOWN].type = BUTTON;
  jsMapping.entry[BUTTON_LOOK_DOWN].channel = IniFile::iniFileTou32(iniFilename, "look_down_button") - 1;
  jsMapping.entry[BUTTON_LOOK_DOWN].jsNumber = IniFile::iniFileTou32(iniFilename, "look_down_js_number");

  jsMapping.entry[BUTTON_ALARM].type = BUTTON;
  jsMapping.entry[BUTTON_ALARM].channel = IniFile::iniFileTou32(iniFilename, "alarm_button") - 1;
  jsMapping.entry[BUTTON_ALARM].jsNumber = IniFile::iniFileTou32(iniFilename, "alarm_js_number");

  jsMapping.entry[BUTTON_ACK_ALARM].type = BUTTON;
  jsMapping.entry[BUTTON_ACK_ALARM].channel = IniFile::iniFileTou32(iniFilename, "ack_alarm_button") - 1;
  jsMapping.entry[BUTTON_ACK_ALARM].jsNumber = IniFile::iniFileTou32(iniFilename, "ack_alarm_js_number");

  jsMapping.entry[BUTTON_START_SAIL].type = BUTTON;
  jsMapping.entry[BUTTON_START_SAIL].channel = IniFile::iniFileTou32(iniFilename, "start_sail_button") - 1;
  jsMapping.entry[BUTTON_START_SAIL].jsNumber = IniFile::iniFileTou32(iniFilename, "start_sail_button_js_number");

  jsMapping.entry[BUTTON_ACCEL].type = BUTTON;
  jsMapping.entry[BUTTON_ACCEL].channel = IniFile::iniFileTou32(iniFilename, "accelerator_button") - 1;
  jsMapping.entry[BUTTON_ACCEL].jsNumber = IniFile::iniFileTou32(iniFilename, "accelerator_button_js_number");


  return jsMapping;
}

#ifdef _WIN32
static LRESULT CALLBACK CustomWndProc(HWND hWnd, UINT message,
				      WPARAM wParam, LPARAM lParam)
{
  switch (message)
    {
    case WM_COMMAND:
      {
	HWND hwndCtl = (HWND)lParam;
	int code = HIWORD(wParam);
      }
      break;
    case WM_DESTROY:
      PostQuitMessage(0);
      return 0;

    }

  return DefWindowProc(hWnd, message, wParam, lParam);
}
#endif

int main(int argc, char ** argv)
{
#ifdef WITH_PROFILING
  IPROF_FUNC;
#endif

  char cwd[1024]={0};

  if(0 != CHDIR("../../resources/"))//Launch from builded sources
    {
      if(0 != CHDIR("/usr/share/bridgecommand"))//Launch from install
	{
	  std::cout << "Bidge Commands not able to get resources files" << std::endl;
	  exit(-1);
	}
    }

  if(GETCWD(cwd, sizeof(cwd)) != NULL) printf("BC::Working Directory : %s\n", cwd);
  

  //User read/write location - look in here first and the exe folder second for files
  std::string userFolder = Utilities::getUserDir();

  //Read basic ini settings
  std::string iniFilename = "bc5.ini";

  if(Utilities::pathExists(userFolder + "bc5.ini"))
    {
      iniFilename = userFolder + "bc5.ini";
    }
    
  std::string scriptToExe = IniFile::iniFileToString(iniFilename, "script_start_BC");

  if (!scriptToExe.empty()) {
    std::string scriptPath;
    if (Utilities::pathExists(userFolder + scriptToExe)) {
      scriptPath = userFolder + scriptToExe;
    } else {
#ifdef _WIN32
      scriptPath = "scripts\\win\\" + scriptToExe;
#else
      scriptPath = "scripts/linux/" + scriptToExe;
#endif

    }
    
    std::cout << "Going to run " << scriptPath << std::endl;

#ifdef _WIN32
    ShellExecute(NULL, "open", scriptPath.c_str(), NULL, NULL, SW_MINIMIZE);
#else
    scriptPath = "\"" + scriptPath + "\"";
    system(scriptPath.c_str());
#endif
  }
	
#ifdef __arm__
  if (IniFile::iniFileTou32(iniFilename, "PA_ALSA_PLUGHW") == 1) {
    setenv("PA_ALSA_PLUGHW", "1", true);
  }
#endif


  int fontSize = 12;
  float fontScale = IniFile::iniFileTof32(iniFilename, "font_scale");
  if (fontScale > 1) {
    fontSize = (int)(fontSize * fontScale + 0.5);
  } else {
    fontScale = 1.0;
  }

  std::string fontName = IniFile::iniFileToString(iniFilename, "font");
  std::string fontPath = "media/fonts/" + fontName + "/" + fontName + "-" + std::to_string(fontSize) + ".xml";
  irr::u32 graphicsWidth = IniFile::iniFileTou32(iniFilename, "graphics_width");
  irr::u32 graphicsHeight = IniFile::iniFileTou32(iniFilename, "graphics_height");
  irr::u32 graphicsDepth = IniFile::iniFileTou32(iniFilename, "graphics_depth");
  bool fullScreen = (IniFile::iniFileTou32(iniFilename, "graphics_mode")==1); //1 for full screen
  bool fakeFullScreen = (IniFile::iniFileTou32(iniFilename, "graphics_mode")==3);
  irr::u32 antiAlias = IniFile::iniFileTou32(iniFilename, "anti_alias"); // 0 or 1 for disabled, 2,4,6,8 etc for FSAA
  irr::u32 directX = IniFile::iniFileTou32(iniFilename, "use_directX"); // 0 for openGl, 1 for directX (if available)
  irr::u32 disableShaders = IniFile::iniFileTou32(iniFilename, "disable_shaders"); // 0 for normal, 1 for no shaders
  if (directX == 1) {
    disableShaders = 1; //FIXME: Hardcoded for no directX shaders
  }
  irr::u32 waterSegments = IniFile::iniFileTou32(iniFilename, "water_segments"); // power of 2
  if (waterSegments == 0) {
    waterSegments = 32;
  }
  irr::u32 numberOfContactPointsX = IniFile::iniFileTou32(iniFilename, "contact_points_X");
  if (numberOfContactPointsX == 0) {
    numberOfContactPointsX = 10;
  }
  irr::u32 numberOfContactPointsY = IniFile::iniFileTou32(iniFilename, "contact_points_Y");
  if (numberOfContactPointsY == 0) {
    numberOfContactPointsY = 30;
  }
  irr::u32 numberOfContactPointsZ = IniFile::iniFileTou32(iniFilename, "contact_points_Z");
  if (numberOfContactPointsZ == 0) {
    numberOfContactPointsZ = 30;
  }
  irr::core::vector3di numberOfContactPoints(numberOfContactPointsX,numberOfContactPointsY,numberOfContactPointsZ);

  irr::f32 minContactPointSpacing = IniFile::iniFileTof32(iniFilename, "contact_points_minSpacing", 100); // Large default

  bool debugMode = (IniFile::iniFileTou32(iniFilename, "debug_mode")==1);

  bool showTideHeight = (IniFile::iniFileTou32(iniFilename, "show_tide_height")==1);

  irr::u32 limitTerrainResolution = IniFile::iniFileTou32(iniFilename, "max_terrain_resolution"); //Default of zero means unlimited


  irr::f32 contactStiffnessFactor = IniFile::iniFileTof32(iniFilename, "contactStiffness_perArea"); //Contact stiffness to use
  irr::f32 contactDampingFactor = IniFile::iniFileTof32(iniFilename, "contactDamping_factor"); //Contact damping factor (roughly proportion of critical)
  irr::f32 lineStiffnessFactor = IniFile::iniFileTof32(iniFilename, "lineStiffness_factor", 1.0); //Line stiffness scaling factor
  irr::f32 lineDampingFactor = IniFile::iniFileTof32(iniFilename, "lineDamping_factor", 1.0); //Line damping factor (roughly proportion of critical)
  irr::f32 frictionCoefficient = IniFile::iniFileTof32(iniFilename, "contactFriction_coefficient", 0.5); //Contact friction coefficient (0-1)
  irr::f32 tanhFrictionFactor = IniFile::iniFileTof32(iniFilename, "contactFriction_tanhFactor", 1); //Contact friction factor (Generally 1-100)
  if (frictionCoefficient < 0) {frictionCoefficient = 0;}
  if (frictionCoefficient > 1) {frictionCoefficient = 1;}
  if (tanhFrictionFactor < 0) {tanhFrictionFactor = 0;}


  //Initial view configuration
  irr::f32 viewAngle = IniFile::iniFileTof32(iniFilename, "view_angle"); //Horizontal field of view
  irr::f32 lookAngle = IniFile::iniFileTof32(iniFilename, "look_angle"); //Initial look angle
  if (viewAngle <= 0) {
    viewAngle = 90;
  }

  irr::f32 cameraMinDistance = IniFile::iniFileTof32(iniFilename, "minimum_distance");
  irr::f32 cameraMaxDistance = IniFile::iniFileTof32(iniFilename, "maximum_distance");
  if (cameraMinDistance<=0) {
    cameraMinDistance = 1;
  }
  if (cameraMaxDistance<=0) {
    cameraMaxDistance = 6*M_IN_NM;
  }

  //Load NMEA settings

  //Thruster info serial output
  std::string thrusterInfoComPort = IniFile::iniFileToString(iniFilename, "ThrusterInfo_ComPort");
  irr::u32 thrusterInfoBaudrate = IniFile::iniFileTou32(iniFilename, "ThrusterInfo_Baudrate", 9600);

  std::string canInterface = IniFile::iniFileToString(iniFilename, "CAN_Interface");

  //Conning
  std::string nmeaComPortConning = IniFile::iniFileToString(iniFilename, "NMEA_ComPort_Conning");
  irr::u32 nmeaBaudrateConning = IniFile::iniFileTou32(iniFilename, "NMEA_Baudrate_Conning", 4800);
  std::string nmeaUDPAddrConning = IniFile::iniFileToString(iniFilename, "NMEA_UDPAddress_Conning");
  std::string nmeaUDPPortConning = IniFile::iniFileToString(iniFilename, "NMEA_UDPPort_Conning");
  std::string nmeaUDPListenPortConning = IniFile::iniFileToString(iniFilename, "NMEA_UDPListenPort_Conning");

  //OpenCpn
  std::string nmeaComPortOpCpn = IniFile::iniFileToString(iniFilename, "NMEA_ComPort_ECDIS");
  irr::u32 nmeaBaudrateOpCpn = IniFile::iniFileTou32(iniFilename, "NMEA_Baudrate_ECDIS", 4800);
  std::string nmeaUDPAddrOpCpn = IniFile::iniFileToString(iniFilename, "NMEA_UDPAddress_ECDIS");
  std::string nmeaUDPPortOpCpn = IniFile::iniFileToString(iniFilename, "NMEA_UDPPort_ECDIS");
  std::string nmeaUDPListenPortOpCpn = IniFile::iniFileToString(iniFilename, "NMEA_UDPListenPort_ECDIS");

  //VDR
  std::string nmeaComPortVDR = IniFile::iniFileToString(iniFilename, "NMEA_ComPort_VDR");
  irr::u32 nmeaBaudrateVDR = IniFile::iniFileTou32(iniFilename, "NMEA_Baudrate_VDR", 4800);
  std::string nmeaUDPAddrVDR = IniFile::iniFileToString(iniFilename, "NMEA_UDPAddress_VDR");
  std::string nmeaUDPPortVDR = IniFile::iniFileToString(iniFilename, "NMEA_UDPPort_VDR");
  std::string nmeaUDPListenPortVDR = IniFile::iniFileToString(iniFilename, "NMEA_UDPListenPort_VDR");

  //Gateway
  std::string nmeaComPortGateway = IniFile::iniFileToString(iniFilename, "NMEA_ComPort_Gateway");
  irr::u32 nmeaBaudrateGateway = IniFile::iniFileTou32(iniFilename, "NMEA_Baudrate_Gateway", 4800);
  std::string nmeaUDPAddrGateway = IniFile::iniFileToString(iniFilename, "NMEA_UDPAddress_Gateway");
  std::string nmeaUDPPortGateway = IniFile::iniFileToString(iniFilename, "NMEA_UDPPort_Gateway");
  std::string nmeaUDPListenPortGateway = IniFile::iniFileToString(iniFilename, "NMEA_UDPListenPort_Gateway");

  
  //Load UDP network settings
  irr::u32 enetSrvPort = IniFile::iniFileTou32(iniFilename, "udp_server_port");
  if (enetSrvPort == 0) {
    enetSrvPort = DEFAULT_PORT;
  }

  std::string enetSrvAddr = IniFile::iniFileToString(iniFilename, "udp_server_address");
  if (enetSrvAddr.empty()) {
    enetSrvAddr = "localhost";
  }

  OperatingMode::Mode mode = OperatingMode::Normal;
  if (IniFile::iniFileTou32(iniFilename, "secondary_mode")==1) {
    mode = OperatingMode::Secondary;
  }
    
  //Sensible defaults if not set
  if (graphicsWidth == 0 || graphicsHeight == 0) {
    irr::core::dimension2d<irr::u32> deskres;
#ifdef _WIN32
    // Get the resolution (of the primary screen). Will be scaled as DPI unaware on Windows.
    deskres.Width=GetSystemMetrics(SM_CXSCREEN);
    deskres.Height=GetSystemMetrics(SM_CYSCREEN);
#else
    // For other OSs, use Irrlicht's resolution call
    irr::IrrlichtDevice *nulldevice = irr::createDevice(irr::video::EDT_OPENGL);
    deskres = nulldevice->getVideoModeList()->getDesktopResolution();
    nulldevice->drop();
        
#endif

    if (graphicsWidth == 0) {
      if (fullScreen || fakeFullScreen) {
	graphicsWidth = deskres.Width;
      } else {
	graphicsWidth = 1200 * fontScale; // deskres.Width*0.8;
	if (graphicsWidth > deskres.Width*0.90) {
	  graphicsWidth = deskres.Width*0.90;
	}
      }
    }
    if (graphicsHeight == 0) {
      if (fullScreen || fakeFullScreen) {
	graphicsHeight = deskres.Height;
      }
      else {
	graphicsHeight = 900 * fontScale; // deskres.Height*0.8;
	if (graphicsHeight > deskres.Height*0.90) {
	  graphicsHeight = deskres.Height*0.90;
	}
      }
    }
  }

  if (graphicsDepth == 0) { graphicsDepth = 32; }

  // Check if collision warning should be shown
  bool showCollided;
  if (IniFile::iniFileTou32(iniFilename, "hide_collision_warning") == 1) {
    showCollided = false;
  } else {
    showCollided = true;
  }

  //load language
  std::string modifier = IniFile::iniFileToString(iniFilename, "lang");
  if (modifier.length()==0) {
    modifier = "en"; //Default
  }
  std::string languageFile = "lang/language-";
  languageFile.append(modifier);
  languageFile.append(".txt");
  if (Utilities::pathExists(userFolder + languageFile)) {
    languageFile = userFolder + languageFile;
  }
  Lang language(languageFile);

  irr::SIrrlichtCreationParameters deviceParameters;

#ifdef _WIN32
  if (fakeFullScreen) {
    int requestedMonitor = IniFile::iniFileTou32(iniFilename, "monitor")-1;
    const char* win32ClassName = "CIrrlichtWindowsTestDialog";
    HINSTANCE hInstance = 0;
    WNDCLASSEX wcex;
    wcex.cbSize = sizeof(WNDCLASSEX);
    wcex.style = CS_HREDRAW | CS_VREDRAW;
    wcex.lpfnWndProc = (WNDPROC)CustomWndProc;
    wcex.cbClsExtra = 0;
    wcex.cbWndExtra = DLGWINDOWEXTRA;
    wcex.hInstance = hInstance;
    wcex.hIcon = NULL;
    wcex.hCursor = LoadCursor(NULL, IDC_ARROW);
    wcex.hbrBackground = (HBRUSH)(COLOR_WINDOW);
    wcex.lpszMenuName = 0;
    wcex.lpszClassName = win32ClassName;
    wcex.hIconSm = 0;
    RegisterClassEx(&wcex);

    RECT rc;
    cMonitorsVec monitors;
    if (requestedMonitor > -1 && (int)monitors.iMonitors.size() > requestedMonitor) {
      rc = monitors.rcMonitors[requestedMonitor];
    } else {
      if (GetSystemMetrics(SM_CMONITORS) > 1) {
        irr::core::stringw locationMessageW = language.translate("moveMessage");
        std::wstring wlocationMessage = std::wstring(locationMessageW.c_str());
        std::string slocationMessage(wlocationMessage.begin(), wlocationMessage.end());
        MessageBoxA(nullptr, slocationMessage.c_str(), "Multi monitor", MB_OK);
      }
      POINT p;
      p.x = 0;
      p.y = 0;
      GetCursorPos(&p);
      HMONITOR monitor = MonitorFromPoint(p, MONITOR_DEFAULTTOPRIMARY);
      MONITORINFO mi;
      mi.cbSize = sizeof(mi);
      GetMonitorInfo(monitor, &mi);
      rc = mi.rcMonitor;
    }

    graphicsWidth = rc.right - rc.left;
    graphicsHeight = rc.bottom - rc.top;
    HWND hWnd = CreateWindowA(win32ClassName, "Bridge Command",
                              WS_VISIBLE | WS_POPUP, rc.left, rc.top, graphicsWidth, graphicsHeight,
                              NULL, NULL, hInstance, NULL);
    deviceParameters.WindowId = hWnd;
  }
#endif

  //create device
  deviceParameters.DriverType = irr::video::EDT_OPENGL;
  //Allow optional directX if available
  if (directX==1) {
    if (irr::IrrlichtDevice::isDriverSupported(irr::video::EDT_DIRECT3D9)) {
      deviceParameters.DriverType = irr::video::EDT_DIRECT3D9;
    } else {
      std::cerr << "DirectX 9 requested but not available.\nThis may be because Bridge Command has been compiled without DirectX support,\nor your system does not support DirectX.\nTrying OpenGL" << std::endl << std::endl;
    }
  }

  deviceParameters.WindowSize = irr::core::dimension2d<irr::u32>(graphicsWidth,graphicsHeight);
  deviceParameters.Bits = graphicsDepth;
  deviceParameters.Fullscreen = fullScreen;
  deviceParameters.AntiAlias = antiAlias;

  irr::IrrlichtDevice* device = irr::createDeviceEx(deviceParameters);
  //Start paused initially
  device->getTimer()->setSpeed(0.0);

  //On Windows, redirect console stderr to log file
  std::string userLog = userFolder + "log.txt";
  std::cout << "User log file is " << userLog << std::endl;
  /*
    FILE * stream = 0;
    #ifdef _WIN32
    errno_t success = freopen_s(&stream, userLog.c_str(), "w", stderr);
    #endif // _WIN32
  */
  if (device == 0) {
    std::cerr << "Could not start - please check your graphics options." << std::endl;
    return(EXIT_FAILURE); //Could not get file system
  }

  device->setWindowCaption(irr::core::stringw(LONGNAME.c_str()).c_str()); //Note: Odd conversion from char* to wchar*!

  irr::video::IVideoDriver* driver = device->getVideoDriver();
  irr::scene::ISceneManager* smgr = device->getSceneManager();

  std::vector<std::string> logMessages;
  DefaultEventReceiver defReceiver(&logMessages, device);
  device->setEventReceiver(&defReceiver);

  //Tell the Ini routine the logger address
  IniFile::irrlichtLogger = device->getLogger();

  device->getLogger()->log("User folder is:");
  device->getLogger()->log(userFolder.c_str());

  smgr->getParameters()->setAttribute(irr::scene::ALLOW_ZWRITE_ON_TRANSPARENT, true);

  //set gui skin and 'flatten' this
  irr::gui::IGUISkin* newskin = device->getGUIEnvironment()->createSkin(irr::gui::EGST_WINDOWS_METALLIC);

  device->getGUIEnvironment()->setSkin(newskin);
  newskin->drop();

  irr::gui::IGUIFont* font = device->getGUIEnvironment()->getFont(fontPath.c_str());
  if (font == NULL) {
    std::cout << "Could not load font " << fontPath << std::endl;
  }
  else {
    //set skin default font
    device->getGUIEnvironment()->getSkin()->setFont(font);
  }


  irr::u32 su = driver->getScreenSize().Width;
  irr::u32 sh = driver->getScreenSize().Height;

  //set size of camera window, based on actual window
  graphicsWidth = su;
  graphicsHeight = sh;
  irr::u32 graphicsWidth3d = su;
  irr::u32 graphicsHeight3d = sh * VIEW_PROPORTION_3D;
  irr::f32 aspect = (irr::f32)su / (irr::f32)sh;
  irr::f32 aspect3d = (irr::f32)graphicsWidth3d / (irr::f32)graphicsHeight3d;

  std::cout << "graphicsWidth: "<< graphicsWidth << " graphicsHeight: " << graphicsHeight << std::endl;
  //Choose scenario
  std::string scenarioName = "";
  std::string hostname = "";
  //Scenario path - default to user dir if it exists
  std::string scenarioPath = "scenarios/";
  if (Utilities::pathExists(userFolder + scenarioPath)) {
    scenarioPath = userFolder + scenarioPath;
  }

  //Find default hostname if set in user directory (hostname.txt)
  if (Utilities::pathExists(userFolder + "/hostname.txt")) {
    hostname=IniFile::iniFileToString(userFolder + "/hostname.txt","hostname");
  }

  //Start sound
  Sound sound;

  if (mode == OperatingMode::Normal) {
    ScenarioChoice scenarioChoice(device,&language);
    scenarioChoice.chooseScenario(scenarioName, mode, scenarioPath, fontScale, enetSrvAddr, enetSrvPort);
  }

  Utilities::trim(hostname);

  //Save hostname in user directory (hostname.txt). Check first that the location exists
  if (!Utilities::pathExists(Utilities::getUserDirBase())) {
    std::string pathToMake = Utilities::getUserDirBase();
    if (pathToMake.size() > 1) {pathToMake.erase(pathToMake.size()-1);} //Remove trailing slash
#ifdef _WIN32
    _mkdir(pathToMake.c_str());
#else
    mkdir(pathToMake.c_str(),0755);
#endif // _WIN32
  }
  if (!Utilities::pathExists(Utilities::getUserDir())) {
    std::string pathToMake = Utilities::getUserDir();
    if (pathToMake.size() > 1) {pathToMake.erase(pathToMake.size()-1);} //Remove trailing slash
#ifdef _WIN32
    _mkdir(pathToMake.c_str());
#else
    mkdir(pathToMake.c_str(),0755);
#endif // _WIN32
  }

  if (Utilities::pathExists(userFolder)) { //TODO: Should we make this if it doesn't exist?
    std::string hostnameFile = userFolder + "/hostname.txt";
    std::ofstream file (hostnameFile.c_str());
    if (file.is_open()) {
      file << "hostname=" << hostname << std::endl;
      file.close();
    }
  }
  //Show loading message
  //Deliberately uses open-sans rather than the user's configured font (fontName, usually
  //comfortaa) - comfortaa's bitmap atlas packs glyph rows tightly enough that tall accent
  //marks from one row bleed into the row above at larger sizes, showing as stray pixels
  //under some letters. open-sans's atlas has proper row spacing and stays clean at this
  //size. Only used for this kind of large decorative headline text - everything else
  //still renders in the user's configured font.
  irr::core::stringw loadingText = language.translate("loadingmsg");
  irr::s32 loadingFontSize = (irr::s32)(32 * fontScale + 0.5);
  std::string loadingFontPath = "media/fonts/open-sans/open-sans-" + std::to_string(loadingFontSize) + ".xml";
  irr::gui::IGUIFont* loadingFont = device->getGUIEnvironment()->getFont(loadingFontPath.c_str());
  irr::gui::IGUIStaticText* loadingMessage = device->getGUIEnvironment()->addStaticText(loadingText.c_str(), irr::core::rect<irr::s32>(0.05*su,0.40*sh,0.95*su,0.60*sh));
  loadingMessage->setTextAlignment(irr::gui::EGUIA_CENTER, irr::gui::EGUIA_CENTER);
  loadingMessage->setOverrideColor(irr::video::SColor(255,20,70,160));
  if (loadingFont != 0) {
    loadingMessage->setOverrideFont(loadingFont);
  }

  irr::s32 loadingQuoteFontSize = (irr::s32)(24 * fontScale + 0.5);
  std::string loadingQuoteFontPath = "media/fonts/open-sans/open-sans-" + std::to_string(loadingQuoteFontSize) + ".xml";
  irr::gui::IGUIFont* loadingQuoteFont = device->getGUIEnvironment()->getFont(loadingQuoteFontPath.c_str());
  irr::gui::IGUIStaticText* loadingQuote = device->getGUIEnvironment()->addStaticText(getRandomLoadingQuote((irr::u32)device->getTimer()->getRealTime()).c_str(), irr::core::rect<irr::s32>(0.15*su,0.62*sh,0.85*su,0.78*sh));
  if (loadingQuoteFont != 0) {
    loadingQuote->setOverrideFont(loadingQuoteFont);
  }
  
  loadingQuote->setTextAlignment(irr::gui::EGUIA_CENTER, irr::gui::EGUIA_UPPERLEFT);
  loadingQuote->setOverrideColor(irr::video::SColor(255,120,120,120));
  device->run();
  driver->beginScene(true, true, irr::video::SColor(0,255,255,255));
  device->getGUIEnvironment()->drawAll();
  driver->endScene();

  //seed random number generator
  std::srand(device->getTimer()->getTime());
    
  //create GUI
  GUIMain guiMain;

  bool secondaryControlWheel = false;
  bool secondaryControlPortEngine = false;
  bool secondaryControlStbdEngine = false;
  bool secondaryControlBowThruster = false;
  bool secondaryControlSternThruster = false;

  if (mode==OperatingMode::Secondary) {
    if (IniFile::iniFileTou32(iniFilename, "secondary_control_wheel") == 1) {
      secondaryControlWheel = true;
    }
    if (IniFile::iniFileTou32(iniFilename, "secondary_control_port_engine") == 1) {
      secondaryControlPortEngine = true;
    } 
    if (IniFile::iniFileTou32(iniFilename, "secondary_control_stbd_engine") == 1) {
      secondaryControlStbdEngine = true;
    }
    if (IniFile::iniFileTou32(iniFilename, "secondary_control_bow_thruster") == 1) {
      secondaryControlBowThruster = true;
    }
    if (IniFile::iniFileTou32(iniFilename, "secondary_control_stern_thruster") == 1) {
      secondaryControlSternThruster = true;
    }

  }

  // Check VR mode
  bool vr3dMode = false;
  if (IniFile::iniFileTou32(iniFilename, "vr_mode")==1) {
    vr3dMode=true;
  }
    
  ModelParameters modelParameters;
  // TODO: most of these intermediate variables can probably be removed.
  modelParameters.mode = mode; 
  modelParameters.vrMode = vr3dMode;
  modelParameters.viewAngle = viewAngle; 
  modelParameters.lookAngle = lookAngle;
  modelParameters.cameraMinDistance = cameraMinDistance; 
  modelParameters.cameraMaxDistance = cameraMaxDistance;
  modelParameters.disableShaders = disableShaders; 
  modelParameters.waterSegments = waterSegments; 
  modelParameters.numberOfContactPoints = numberOfContactPoints; 
  modelParameters.minContactPointSpacing = minContactPointSpacing; 
  modelParameters.contactStiffnessFactor = contactStiffnessFactor; 
  modelParameters.contactDampingFactor = contactDampingFactor; 
  modelParameters.frictionCoefficient = frictionCoefficient; 
  modelParameters.tanhFrictionFactor = tanhFrictionFactor;
  modelParameters.lineStiffnessFactor = lineStiffnessFactor;
  modelParameters.lineDampingFactor = lineDampingFactor; 
  modelParameters.limitTerrainResolution = limitTerrainResolution;
  modelParameters.secondaryControlWheel = secondaryControlWheel;
  modelParameters.secondaryControlPortEngine = secondaryControlPortEngine;
  modelParameters.secondaryControlStbdEngine = secondaryControlStbdEngine;
  modelParameters.secondaryControlBowThruster = secondaryControlBowThruster;
  modelParameters.secondaryControlSternThruster = secondaryControlSternThruster;
  modelParameters.debugMode = debugMode;

  //Serial com to thruster joystick, usefull to light bow/stern led(s) if ship is equipped
  ThrusterSerial thrusterSerial;

  CanBus canBus;
  const uint32_t canButtonId = 0x00410180;
  const uint8_t canButtonHorn = 0x0B;
  const uint8_t canButtonBell = 0x09;
  const uint8_t canButtonGong = 0x0A;

  //create NMEA serial port and UDP, linked to model
  NMEA nmeaConning;
  NMEA nmeaOpCpn;
  NMEA nmeaVDR;
  NMEA nmeaGateway;
  
  nmeaConning.Init(device->getTimer()->getRealTime(), nmeaComPortConning, nmeaBaudrateConning, nmeaUDPAddrConning, nmeaUDPPortConning, nmeaUDPListenPortConning);
  nmeaOpCpn.Init(device->getTimer()->getRealTime(), nmeaComPortOpCpn, nmeaBaudrateOpCpn, nmeaUDPAddrOpCpn, nmeaUDPPortOpCpn, nmeaUDPListenPortOpCpn);
  nmeaVDR.Init(device->getTimer()->getRealTime(), nmeaComPortVDR, nmeaBaudrateVDR, nmeaUDPAddrVDR, nmeaUDPPortVDR, nmeaUDPListenPortVDR);
  nmeaGateway.Init(device->getTimer()->getRealTime(), nmeaComPortGateway, nmeaBaudrateGateway, nmeaUDPAddrGateway, nmeaUDPPortGateway, nmeaUDPListenPortGateway);
 
  
  Network network;
  network.Connect(enetSrvAddr, enetSrvPort, mode);

  ScenarioData scenarioData;

  if(mode == OperatingMode::Normal)
    {
      scenarioData = Utilities::getScenarioDataFromFile(scenarioPath + scenarioName, scenarioName);
    }
  else
    {
      irr::core::stringw waitingMessage = language.translate("secondaryWait");
      waitingMessage += network.GetIPServer().c_str();
      loadingMessage->setText(waitingMessage.c_str());
      device->run();
      driver->beginScene(true, true, irr::video::SColor(0,200,200,200));
      device->getGUIEnvironment()->drawAll();
      driver->endScene();
      device->getCursorControl()->setVisible(false);
      //Get the data
      Message inMsg;
      eCmdMsg msgType = E_CMD_MESSAGE_UNKNOWN;
      void* dataScn = NULL;

      while(device->run() && msgType != E_CMD_MESSAGE_SCENARIO && msgType != E_CMD_MESSAGE_SHUTDOWN)
	{
	  network.WaitMessage(inMsg, msgType, &dataScn, 1000);
	}
      if (msgType == E_CMD_MESSAGE_SHUTDOWN)
	{
	  std::cout << "Shutdown requested by master, closing." << std::endl;
	  device->closeDevice();
	  return EXIT_SUCCESS;
	}
      if(dataScn != NULL)
	{
	  std::string scnStr((char*)dataScn);
	  scenarioData.deserialise(scnStr);
	}
    }
  //std::string serialisedScenarioData = scenarioData.serialise(false);

  //loadingMessage->remove(); loadingMessage = 0;
  bool bEnd = false;

  std::thread taskWaitingNet(Update::WaitingScenario, &network, &bEnd);

  SimulationModel model(device, &guiMain, &sound, scenarioData, modelParameters);

  nmeaConning.SetModelData(model.getOwnShip(), model.getOtherShips(), model.getTerrain(), model.getWind(), model.getRadarCalculation(), 100);
  nmeaOpCpn.SetModelData(model.getOwnShip(), model.getOtherShips(), model.getTerrain(), model.getWind(), model.getRadarCalculation());
  nmeaVDR.SetModelData(model.getOwnShip(), model.getOtherShips(), model.getTerrain(), model.getWind(), model.getRadarCalculation());
  nmeaGateway.SetModelData(model.getOwnShip(), model.getOtherShips(), model.getTerrain(), model.getWind(), model.getRadarCalculation());

  
  bEnd = true;
  taskWaitingNet.join();

  if (mode == OperatingMode::Normal)
    {
      std::string msgScn = model.getSerialisedScenario();
      network.SendMessage(msgScn);
    }

  // Set up the VR interface
  VRInterface vrInterface(device, device->getSceneManager(), device->getVideoDriver(), su, sh);

  // Remove loading message, as not needed again
  loadingMessage->remove(); loadingMessage = 0;
  loadingQuote->remove(); loadingQuote = 0;


  // Load the VR interface, allowing link to model
  int vrSuccess = -1;
  if (vr3dMode) {
    vrSuccess = vrInterface.load(&model);
    std::cout << "vrSuccess=" << vrSuccess << std::endl;
  }

  //Load the gui
  bool hideEngineAndRudder=false;
  // Hide engine/wheel inputs if not used (todo: control individually?)
  if (mode==OperatingMode::Secondary) {
    if (secondaryControlWheel || 
	secondaryControlPortEngine || 
	secondaryControlStbdEngine || 
	secondaryControlBowThruster ||
	secondaryControlSternThruster) {
      hideEngineAndRudder=false;
    } else {
      hideEngineAndRudder=true;
    }
  }

  guiMain.load(device, model.getOwnShip(), model.getLines(), &language, &logMessages, hideEngineAndRudder, showTideHeight, model.getOwnShip()->getThruster().HasBowThruster(), model.getOwnShip()->getThruster().HasSternThruster(), showCollided, vr3dMode, fontScale);

  thrusterSerial.Init(thrusterInfoComPort, thrusterInfoBaudrate);
  thrusterSerial.Send(model.getOwnShip()->getThruster().HasBowThruster(), model.getOwnShip()->getThruster().HasSternThruster());

  if (canBus.Open(canInterface))
    canBus.SetFilters({{canButtonId, 0x1FFFFFFF}});

  //load realistic water
  //RealisticWaterSceneNode* realisticWater = new RealisticWaterSceneNode(smgr, 4000, 4000, "./",irr::core::dimension2du(512, 512),smgr->getRootSceneNode());

  //load joystick setup
  sJsConf jsConf;
  sJsMapping jsMapping = getJoystickSetup(iniFilename, jsConf);

  //create event receiver, linked to model
  MyEventReceiver receiver(device, &model, &guiMain, &network, &vrInterface, &logMessages, &language);
  device->setEventReceiver(&receiver);

  JoyStick hJoySticks(jsMapping, jsConf);

  hJoySticks.Init(&model, &guiMain);
    
  //Load sound files
  sound.load(model.getOwnShip()->getBasePath());


  sound.setVolumeWave(IniFile::iniFileTof32(iniFilename, "wave_volume"));


  //Set up initial options
  if (IniFile::iniFileTou32(iniFilename, "hide_instruments_min")==1) {
    guiMain.hide2dInterface();
  }
  if (IniFile::iniFileTou32(iniFilename, "hide_instruments_max")==1) {
    guiMain.hide2dInterfaceFull();
  }
    
  if (IniFile::iniFileTou32(iniFilename, "full_radar")==1) {
    guiMain.setLargeRadar(true);
    model.getRadarCalculation()->setRadarDisplayRadius(guiMain.getRadarPixelRadius());
    guiMain.hide2dInterface();
  }
  if (IniFile::iniFileTou32(iniFilename, "arpa_on")==1) {
    guiMain.setARPAComboboxes(2); // 0: Off/Manual, 1: MARPA, 2: ARPA
    model.getRadarCalculation()->setArpaMode(2);
  }
  irr::u32 radarStartupMode = IniFile::iniFileTou32(iniFilename, "radar_mode");
  if (radarStartupMode==1) {
    model.getRadarCalculation()->setCourseUp();
  }
  if (radarStartupMode==2) {
    model.getRadarCalculation()->setHeadUp();
  }

  //set up timing for NMEA

  //    Profiling
  //    Profiler networkProfile("Network");
  //    Profiler nmeaProfile("NMEA");
  //    Profiler modelProfile("Model");
  //    Profiler renderSetupProfile("Render setup");
  //    Profiler renderRadarProfile("Render radar");
  //    Profiler renderProfile("3d render");
  //    Profiler guiProfile("GUI render");
  //    Profiler renderFinishProfile("Render finish");

  sound.StartSound();
	
  //main loop

  //unsigned int before = device->getTimer()->getTime();
  //unsigned int now;

  while(device->run())
    {
      //now = device->getTimer()->getTime();
      //std::cout << "Delta: " << now - before << " ms\n";
      //before = now;

      {
          IPROF("Network");

         Update::UpdateNetwork(&model, &network, mode);

      }


       { IPROF("NMEA");

	 if (!nmeaUDPListenPortConning.empty()) nmeaConning.Receive();
	 if (!nmeaComPortConning.empty() || (!nmeaUDPAddrConning.empty() && !nmeaUDPPortConning.empty())) nmeaConning.Update(model.getTime());
	 if (!nmeaComPortConning.empty())  nmeaConning.SendSerial();
	 if (!nmeaUDPAddrConning.empty() && !nmeaUDPPortConning.empty()) nmeaConning.SendUdp();
	 nmeaConning.ClearQueue();

	 if (!nmeaUDPListenPortOpCpn.empty()) nmeaOpCpn.Receive();
	 if (!nmeaComPortOpCpn.empty() || (!nmeaUDPAddrOpCpn.empty() && !nmeaUDPPortOpCpn.empty())) nmeaOpCpn.Update(model.getTime());
	 if (!nmeaComPortOpCpn.empty())  nmeaOpCpn.SendSerial();
	 if (!nmeaUDPAddrOpCpn.empty() && !nmeaUDPPortOpCpn.empty()) nmeaOpCpn.SendUdp();
	 nmeaOpCpn.ClearQueue();

	 if (!nmeaUDPListenPortVDR.empty()) nmeaVDR.Receive();
	 if (!nmeaComPortVDR.empty() || (!nmeaUDPAddrVDR.empty() && !nmeaUDPPortVDR.empty())) nmeaVDR.Update(model.getTime());
	 if (!nmeaComPortVDR.empty())  nmeaVDR.SendSerial();
	 if (!nmeaUDPAddrVDR.empty() && !nmeaUDPPortVDR.empty()) nmeaVDR.SendUdp();
	 nmeaVDR.ClearQueue();

	 if (!nmeaUDPListenPortGateway.empty()) nmeaGateway.Receive();
	 if (!nmeaComPortGateway.empty() || (!nmeaUDPAddrGateway.empty() && !nmeaUDPPortGateway.empty())) nmeaGateway.Update(model.getTime());
	 if (!nmeaComPortGateway.empty())  nmeaGateway.SendSerial();
	 if (!nmeaUDPAddrGateway.empty() && !nmeaUDPPortGateway.empty()) nmeaGateway.SendUdp();
	 nmeaGateway.ClearQueue();
      }

      { IPROF("CAN");
	uint32_t canId;
	std::vector<uint8_t> canData;
	bool canExtended;
	while (canBus.Receive(canId, canData, canExtended))
	  {
	    if (!canExtended || canId != canButtonId || canData.size() < 2)
	      continue;
	    bool pressed = canData[1] != 0;
	    if (canData[0] == canButtonHorn)
	      {
		if (pressed)
		  model.getSound()->startHorn();
		else
		  model.getSound()->endHorn();
	      }
	    else if (canData[0] == canButtonBell)
	      {
		if (pressed)
		  model.getSound()->startBell();
		else
		  model.getSound()->endBell();
	      }
	    else if (canData[0] == canButtonGong)
	      {
		if (pressed)
		  model.getSound()->startGong();
		else
		  model.getSound()->endGong();
	      }
	  }
      }
      { IPROF("Render setup");
        driver->setViewPort(irr::core::rect<irr::s32>(0,0,graphicsWidth,graphicsHeight)); //Full screen before beginScene
        driver->beginScene(irr::video::ECBF_COLOR|irr::video::ECBF_DEPTH, model.getRadarCalculation()->getRadarSurroundColour());
	//        renderSetupProfile.toc();

	//        renderRadarProfile.tic();

      }
      bool fullScreenRadar = guiMain.getLargeRadar();
      { IPROF("Render radar");
	if (model.getRadarCalculation()->isRadarOn()) {
	  //radar view portion
	  if (graphicsHeight>graphicsHeight3d && (guiMain.getShowInterface() || fullScreenRadar)) {
	    model.getWater()->setVisible(false); //Hide the reflecting water, as this updates itself on drawAll()
	    if (fullScreenRadar) {
	      driver->setViewPort(guiMain.getLargeRadarRect());
	    } else {
	      driver->setViewPort(guiMain.getSmallRadarRect());
	    }
	    model.getRadarCamera()->setActive();
	    smgr->drawAll();
	    model.getWater()->setVisible(true); //Re-show the water
	  }
	}

	//       renderRadarProfile.toc();
	//       renderProfile.tic();
      }{ IPROF("Render");

        //3d view portion
	model.getCamera()->setActive(); //Note that the NavLights expect the main camera to be active, so they know where they're being viewed from

        // Normal rendering
        if (!fullScreenRadar) {
	  if (guiMain.getShowInterface()) {
	    driver->setViewPort(irr::core::rect<irr::s32>(0, 0, graphicsWidth3d, graphicsHeight3d));
	    model.getCamera()->updateViewport(aspect3d);
	  }
	  else {
	    driver->setViewPort(irr::core::rect<irr::s32>(0, 0, graphicsWidth, graphicsHeight));
	    model.getCamera()->updateViewport(aspect);
	  }
            
	  smgr->drawAll();
            
            
        }

        if (vr3dMode && vrSuccess == 0) {
            
	  // Set aspect ratio
	  irr::f32 aspectRatioVR = vrInterface.getAspectRatio();
	  model.getCamera()->updateViewport(aspectRatioVR);

	  // Process events
	  int runtimeEventSuccess = vrInterface.runtimeEvents(); // TODO: Use return value here, e.g. to trigger close?
            
	  // Render and get inputs from VR
	  if (runtimeEventSuccess == 0) {
	    vrInterface.update();
	  }
        }

	//       renderProfile.toc();

	//       guiProfile.tic();
      }{ IPROF("Model");
        model.update();
	//        modelProfile.toc();


        //Set up

	//        renderSetupProfile.tic();
      }{ IPROF("GUI");
        //gui
        driver->setViewPort(irr::core::rect<irr::s32>(0, 0, 10, 10));//Set to a dummy value first to force the next call to make the change
        driver->setViewPort(irr::core::rect<irr::s32>(0,0,graphicsWidth,graphicsHeight)); //Full screen for gui

        // Gradient over left panel + radar square corners, but NOT the radar circle
        if (guiMain.getShowInterface() && !guiMain.getLargeRadar()) {
          irr::video::SColor gradTop   (255,  70, 100, 155);
          irr::video::SColor gradBottom(255,  20,  35,  60);
          irr::core::rect<irr::s32> radarRect = guiMain.getSmallRadarRect();
          irr::s32 cx = (radarRect.UpperLeftCorner.X + radarRect.LowerRightCorner.X) / 2;
          irr::s32 cy = (radarRect.UpperLeftCorner.Y + radarRect.LowerRightCorner.Y) / 2;
          irr::s32 r  = (radarRect.LowerRightCorner.Y - radarRect.UpperLeftCorner.Y) / 2;

          // Left panel (full height)
          driver->draw2DRectangle(
            irr::core::rect<irr::s32>(0, graphicsHeight3d, radarRect.UpperLeftCorner.X, graphicsHeight),
            gradTop, gradTop, gradBottom, gradBottom);

          // Radar square corners — per scanline, skipping the circle
          irr::s32 panelH = (irr::s32)graphicsHeight - (irr::s32)graphicsHeight3d;
          for (irr::s32 y = (irr::s32)graphicsHeight3d; y < (irr::s32)graphicsHeight; y++) {
            irr::f32 t = (irr::f32)(y - (irr::s32)graphicsHeight3d) / (irr::f32)panelH;
            irr::u32 rv = (irr::u32)(70  * (1.0f-t) + 20 * t);
            irr::u32 gv = (irr::u32)(100 * (1.0f-t) + 35 * t);
            irr::u32 bv = (irr::u32)(155 * (1.0f-t) + 60 * t);
            irr::video::SColor rowColor(255, rv, gv, bv);

            irr::f32 relY = (irr::f32)(y - cy);
            if (relY * relY < (irr::f32)(r * r)) {
              // Inside circle row: fill only the left and right corners
              irr::s32 hw = (irr::s32)sqrtf((irr::f32)(r*r) - relY*relY);
              if (cx - hw > radarRect.UpperLeftCorner.X)
                driver->draw2DRectangle(rowColor,
                  irr::core::rect<irr::s32>(radarRect.UpperLeftCorner.X, y, cx - hw, y + 1));
              if (cx + hw < radarRect.LowerRightCorner.X)
                driver->draw2DRectangle(rowColor,
                  irr::core::rect<irr::s32>(cx + hw, y, radarRect.LowerRightCorner.X, y + 1));
            } else {
              // Outside circle row: fill full square width
              driver->draw2DRectangle(rowColor,
                irr::core::rect<irr::s32>(radarRect.UpperLeftCorner.X, y, radarRect.LowerRightCorner.X, y + 1));
            }
          }
        }

        guiMain.drawGUI();

	//       guiProfile.toc();
      }{ IPROF("End scene");
	//       renderFinishProfile.tic();
        driver->endScene();
	//       renderFinishProfile.toc();
      }

    }

#ifdef WITH_PROFILING
  InternalProfiler::aggregateEntries();

  std::cout << "\nThe profiler stats so far:\n"
    "WHAT: AVG_TIME (TOTAL_TIME / TIMES_EXECUTED)"
    "\nAll times in micro seconds\n"
	    << InternalProfiler::stats << std::endl;
#endif

    
  // Close down OpenXR and clean up
  if (vr3dMode && vrSuccess == 0) {
    vrInterface.unload();
    std::cout << "Unloaded OpenXR" << std::endl;
  }

  device->drop();

  scriptToExe = IniFile::iniFileToString(iniFilename, "script_stop_BC");
  if (!scriptToExe.empty()) {
    std::string scriptPath;
    if (Utilities::pathExists(userFolder + scriptToExe)) {
      scriptPath = userFolder + scriptToExe;
    } else {
#ifdef _WIN32
      scriptPath = "scripts\\win\\" + scriptToExe;
#else
      scriptPath = "scripts/linux/" + scriptToExe;
#endif    
    }
    
    std::cout << "Going to run " << scriptPath << std::endl;

#ifdef _WIN32
    ShellExecute(NULL, "open", scriptPath.c_str(), NULL, NULL, SW_MINIMIZE);
#else
    scriptPath = "\"" + scriptPath + "\"";
    system(scriptPath.c_str());
#endif
  }

  //Save log messages out
  //Note that stderr has also been redirected to this file on windows, so it will contain anything from cerr, as well as these log messages
  //Save log messages to user directory, into log.txt, overwrite old file with that name
  std::ofstream logFile;
  /*
    if (stream) {
    fclose(stream);
    logFile.open(userLog, std::ofstream::app); //Append
    }
    else {
  */
  logFile.open(userLog); //Overwrite
  /*
    }
  */


  for (unsigned int i=0;i<logMessages.size();i++) {
    if (logFile.good()) {
      //Check we're not creating an excessively long file
      if (i<=1000 && logMessages.at(i).length() <=1000) {
	logFile << "Log: " << logMessages.at(i) << std::endl;
      }
    }
  }

  //End
  return(0);
}
