#include "Credits.hpp"
#include "Constants.hpp"

static irr::core::stringw getSomosCredits(){

  irr::core::stringw creditsString(L"========== SOMOS PROJECT ==========\n\n");
  creditsString.append(L"Modified version of Bridge Command, developed by ENSM Nantes\nhttps://somos-project.fr\nSource code: https://github.com/ENSM-Nantes/bc\n\n");
  creditsString.append(L"Main additions:\n");
  creditsString.append(L"> Wind propulsion: Rotors and suction sails\n");
  creditsString.append(L"> Ship dynamics: 4-DOF MathematicalModel for manoeuvring simulation including roll motion \n");
  creditsString.append(L"> ShipPolar: Software to manage avalaible sails\n");
  creditsString.append(L"> ShipEditor: Software to edit all the boats\n");
  creditsString.append(L"> Usable with an OpenBridge conning\n");
  creditsString.append(L"> Update : UI, source code reorganization, network rework, full NMEA sentences, CAN, scripts automation\n\n");
  creditsString.append(L"Development team:\n");
  creditsString.append(L"> Pedro Merino-Laso\n");
  creditsString.append(L"> Florent Richard\n\n");
  creditsString.append(L"Partners and funding:\n");
  creditsString.append(L"> ENSTA Bretagne : https://www.ensta.fr\n");  
  creditsString.append(L"> OpenBridge : https://www.openbridge.no\n");
  creditsString.append(L"> AID (Agence de l'innovation de défense) : https://www.defense.gouv.fr/aid\n\n");  
  creditsString.append(L"Thanks to :\n");
  creditsString.append(L"> Lamia Djafri to help us with the 4-DOF Mathematical Model\n\n");
  
  return creditsString;
}

static irr::core::stringw getLegacyCredits(){

  irr::core::stringw creditsString(L"========== ORIGINAL BRIDGE COMMAND ==========\n\n");
  creditsString.append(L"Copyright (C) James Packer\nhttps://www.bridgecommand.co.uk\n\n");
  creditsString.append(L"In memory of Sergio Fuentes, who provided many useful suggestions for the program's development.\n\n");
  creditsString.append(L"Many thanks to those who have made their models available for use in Bridge Command:\n");
  creditsString.append(L"> Juergen Klemp\n");
  creditsString.append(L"> Simon D Richardson\n");
  creditsString.append(L"> Jason Simpson\n");
  creditsString.append(L"> Ragnar\n");
  creditsString.append(L"> Thierry Videlaine\n");
  creditsString.append(L"> NETC (Naval Education and Training Command)\n");
  creditsString.append(L"> Sky image from 0ptikz\n\n");
  creditsString.append(L"Many thanks to Ken Trethewey for making his images of the Eddystone lighthouse available.\n\n");

  creditsString.append(L"Many thanks to contributors including David Elir Evans, Antoine Saillard, Konrad Wolsing, Jan Bauer, AndreySSH, Manfred, ceeac.\n\n");

  return creditsString;
}

static irr::core::stringw getLicenceCredits(){

  irr::core::stringw creditsString(L"========== LICENCE AND LIBRARIES ==========\n\n");
  creditsString.append(L"Bridge Command is free software; you can redistribute it and/or modify it under the terms of the GNU General Public License version 2 as published by the Free Software Foundation.\n\n");
  creditsString.append(L"Bridge Command  is distributed  in the  hope that  it will  be useful, but WITHOUT ANY WARRANTY; without even the implied  warranty of  MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE. See the GNU General Public License for more details.\n\n");

  creditsString.append(L"Bridge Command uses the Irrlicht Engine, the ENet networking library, ASIO, PortAudio, water based on Keith Lantz FFT water implementation, RealisticWaterSceneNode by elvman, AIS Parser by Brian C. Lane, and the Serial library by William Woodall. Bridge Command depends on libsndfile, which is released under the GNU Lesser General Public License version 2.1 or 3.\n\n");

  creditsString.append(L"The Irrlicht Engine is based in part on the work of the Independent JPEG Group, the zlib, and libpng.");

  return creditsString;
}

irr::core::stringw getCredits(){

  irr::core::stringw creditsString(SHORTNAME.c_str());
  creditsString.append(L" v");
  creditsString.append(irr::core::stringw(VERSION.c_str()));
  creditsString.append(L"\nBased on Bridge Command ");
  creditsString.append(irr::core::stringw(LEGACYVERSION.c_str()));
  creditsString.append(L"\n\n");
  creditsString.append(getSomosCredits());
  creditsString.append(getLegacyCredits());
  creditsString.append(getLicenceCredits());

  return creditsString;
}
