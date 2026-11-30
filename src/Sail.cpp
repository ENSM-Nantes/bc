#include "Sail.hpp"
#include "Constants.hpp"
#include <iostream>
#include <cmath>
#include <vector>

Sail::Sail(void)
{
  mOnOff = false;
  mWaitForStop = false;
  mWaitForStart = false;
  mRotDirection = -1;
  mSuctionOn = false;
  mBodyAngle = 0;
  mFlapAngle = 0;
  memset(mFlapPivot, 0, sizeof(mFlapPivot));
  mDimCountX = 0;
  mDimCountY = 0;
  mSailsCount = 0;
  mSailsType = "";
  mSailsSize = "";
  memset(mSailsPos, 0, sizeof(mSailsPos));
  memset(mSailsScene, 0, sizeof(mSailsScene));
  mCountMeshScene = 0;
  mSailVarY = 0;
  mSailVarX = 0;
  mStw = {0};
  mTws = {0};
  mTwa = {0};
  mRotSpeed = 0;
  mSpeedThroughWater = 0;
  mTrueWindSpeed = 0;
  mApparentWindDir = 0;
  mT << 0, 0, 0;
}

Sail::Sail(const std::string aPolarFile, std::string aVarNameX, std::string aVarNameY)
  : Sail()
{
  OpenPolar(aPolarFile, aVarNameX, aVarNameY);
}

Sail::~Sail()
{
  nc_close(mIdPolarFile);
}

int Sail::OpenPolar(const std::string aPolarFile, std::string aVarNameX, std::string aVarNameY)
{
  if(!aPolarFile.empty() && !aVarNameX.empty() && !aVarNameY.empty())
    {
      int errRet = nc_open(aPolarFile.c_str(), NC_NOWRITE, &mIdPolarFile);
      if(errRet == NC_NOERR)
	{
	  errRet = nc_inq_varid(mIdPolarFile, aVarNameX.c_str(), &mSailVarX);
	  if(errRet != NC_NOERR)
	    {
	      nc_close(mIdPolarFile);
	    }
	  else
	    {
	      errRet = nc_inq_varndims(mIdPolarFile, mSailVarX, &mDimCountX);
	      if(errRet != NC_NOERR)
		{
		  nc_close(mIdPolarFile);
		}
	    }

	  errRet = nc_inq_varid(mIdPolarFile, aVarNameY.c_str(), &mSailVarY);
	  if(errRet != NC_NOERR)
	    {
	      nc_close(mIdPolarFile);
	    }
	  else
	    {
	      errRet = nc_inq_varndims(mIdPolarFile, mSailVarY, &mDimCountY);
	      if(errRet != NC_NOERR)
		{
		  nc_close(mIdPolarFile);
		}

	      return 0;
	    }
	}
    }

  return -1;
}

int Sail::InitPolar(std::string aSpeedWaterVarName, std::string aWindSpeedVarName, std::string aWindAngleVarName)
{
  int err = -1;
  
  if(TOTAL_SAIL_DIM_COUNT == mDimCountX && TOTAL_SAIL_DIM_COUNT == mDimCountY)
    {
      int speedTroughWaterVar, trueWindSpeedVar, trueWindAngleVar;
      size_t stwSize, twsSize, twaSize; //2 last dims not used
      int dimIds[NC_MAX_VAR_DIMS];
      int nDims;

      nc_inq_varid(mIdPolarFile, aSpeedWaterVarName.c_str(), &speedTroughWaterVar);
      nc_inq_varid(mIdPolarFile, aWindSpeedVarName.c_str(), &trueWindSpeedVar);
      nc_inq_varid(mIdPolarFile, aWindAngleVarName.c_str(), &trueWindAngleVar);

      //speedThroughWaterVar
      nc_inq_varndims(mIdPolarFile, speedTroughWaterVar, &nDims);
      nc_inq_vardimid(mIdPolarFile, speedTroughWaterVar, dimIds);
      nc_inq_dimlen(mIdPolarFile, dimIds[0], &stwSize);

      //trueWindSpeedVar
      nc_inq_varndims(mIdPolarFile, trueWindSpeedVar, &nDims);
      nc_inq_vardimid(mIdPolarFile, trueWindSpeedVar, dimIds);
      nc_inq_dimlen(mIdPolarFile, dimIds[0], &twsSize);

      //trueWindAngleVar
      nc_inq_varndims(mIdPolarFile, trueWindAngleVar, &nDims);
      nc_inq_vardimid(mIdPolarFile, trueWindAngleVar, dimIds);
      nc_inq_dimlen(mIdPolarFile, dimIds[0], &twaSize);

      mStw.resize(stwSize);
      mTws.resize(twsSize);
      mTwa.resize(twaSize);

      /*Store data*/
      nc_get_var_float(mIdPolarFile, speedTroughWaterVar, mStw.data());
      nc_get_var_float(mIdPolarFile, trueWindSpeedVar, mTws.data());
      nc_get_var_float(mIdPolarFile, trueWindAngleVar, mTwa.data());

      err=0;
    }

  return err;
}

void Sail::Init(int aSailsCount, std::string aSailsType, std::string aSailsSize, float (*aSailsPos)[3])
{
  mSailsCount = aSailsCount;
  mSailsType = aSailsType;
  mSailsSize = aSailsSize;

  for(unsigned char i=0;i<mSailsCount;i++)
    {
      mSailsPos[i][0] = aSailsPos[i][0];
      mSailsPos[i][1] = aSailsPos[i][1];
      mSailsPos[i][2] = aSailsPos[i][2];
    }
}

void Sail::SetMeshScene(irr::scene::IMeshSceneNode *aMeshScene)
{
  if(mCountMeshScene < SAILS_MAX)
    mSailsScene[mCountMeshScene] = aMeshScene;

  mCountMeshScene++;

}

irr::scene::IMeshSceneNode* Sail::GetMeshScene(unsigned char aIndex)
{
  return mSailsScene[aIndex];
}

unsigned char Sail::GetCount(void)
{
  return mSailsCount;
}

std::string Sail::GetType(void)
{
  return Sail::mSailsType;
}

std::string Sail::GetSize(void)
{
  return mSailsSize;
}

float (*Sail::GetPos(void))[3]
{
  return mSailsPos;
}

void Sail::SetOnOff(bool aOnOff)
{
  if(!mWaitForStop && !mWaitForStart)
    {
      mOnOff = aOnOff;
      //std::cout << "mWaitForStop : " << mWaitForStop << std::endl;
      //std::cout << "mWaitForStart : " << mWaitForStart << std::endl;
      //std::cout << "mOnOff : " << mOnOff << std::endl;
    }
}

void Sail::ToggleOnOff(void)
{
  if(GetType() == "Suction")
    mSuctionOn = !mSuctionOn;
  else
    SetOnOff(!mOnOff);
}

void Sail::SetRotDirection(std::string aRotDirection)
{
  if(!mWaitForStop && !mWaitForStart)
    {
      if(aRotDirection == "left")
	mRotDirection = -1;
      else
	mRotDirection = 1;
    }
}

float Sail::GetRotSpeed(void)
{
  return mRotSpeed;
}

bool Sail::GetOnOff(void)
{
  return mOnOff;
}

int Sail::GetRotDirection(void)
{
  return mRotDirection;
}

void Sail::ReverseRotDirection(void)
{
  if(GetType() == "Rotor")
    SetRotDirection(mRotDirection == 1 ? "left" : "right");
}

void Sail::SetSuctionOn(bool aSuctionOn)
{
  mSuctionOn = aSuctionOn;
}

void Sail::SetBodyAngle(float aBodyAngle)
{
  mBodyAngle = aBodyAngle;
}

void Sail::SetFlapAngle(float aFlapAngle)
{
  mFlapAngle = aFlapAngle;
}

void Sail::StepBodyAngle(float aStep)
{
  if(GetType() == "Suction")
    mBodyAngle = remainderf(mBodyAngle + aStep, 360.0f);
}

void Sail::StepFlapAngle(float aStep)
{
  if(GetType() == "Suction")
    mFlapAngle = fmaxf(-SUCTION_FLAP_MAX, fminf(SUCTION_FLAP_MAX, mFlapAngle + aStep));
}

//aAwaDeg : apparent wind angle, negative to port. Same rule as ShipPolars
float Sail::GetSuctionEfficiency(double aAwaDeg)
{
  float awa = (float)aAwaDeg;
  //Incidence between the body and the apparent wind [-180, 180[
  float aoa = fmodf(mBodyAngle - awa + 540.0f, 360.0f) - 180.0f;
  float fSuction = mSuctionOn ? 1.0f : SUCTION_OFF_FACTOR;
  float fFlap, fAoa;

  //Flap on the windward side : flap and wind on the same side
  if(fabsf(mFlapAngle) < 1.0f)
    fFlap = SUCTION_FLAP_ZERO_FACTOR;
  else if(mFlapAngle * awa < 0)
    fFlap = 0;
  else
    fFlap = fmaxf(SUCTION_FLAP_ZERO_FACTOR, fabsf(mFlapAngle) / SUCTION_FLAP_MAX);

  //Body turned from the apparent wind toward the bow
  if(fabsf(awa) > SUCTION_DOWNWIND_DEG)
    fAoa = 1;
  else if(aoa * awa >= 0)
    fAoa = 0;
  else if(fabsf(aoa) <= SUCTION_AOA_OPT)
    fAoa = fabsf(aoa) / SUCTION_AOA_OPT;
  else
    fAoa = fmaxf(0, 1 - (fabsf(aoa) - SUCTION_AOA_OPT) / (SUCTION_AOA_MAX - SUCTION_AOA_OPT));

  return fSuction * fFlap * fAoa;
}

void Sail::UpdateMesh(irr::IrrlichtDevice *aDev)
{
  static float time = 0, timeStart = 0, timeStop = 0, timeOn = 0, timeOff = 0;
  
  if(GetType() == "Rotor")
    {
      static float angle = 0, angleRotSec = 0, speedCoeff = 0;
      static bool initStart = true, initStop = false, initSimu = false;
      
      time = aDev->getTimer()->getTime() / 1000.0f;

      float fps = aDev->getVideoDriver()->getFPS();

      if(fps > 0)
	angleRotSec = 360.0f / fps;

      //std::cout << "time : " << time << std::endl;
      //std::cout << "angleRotSec : " << angleRotSec << std::endl;
      
      if(mOnOff && !mWaitForStop)
	{
	  initStop = true;
	  mWaitForStart = true;
	  
	  if(initStart)
	    {
	      initSimu = true;
	      initStart = false;
	      timeStart = time;
	    }

	  timeOn = time - timeStart;

	  if(timeOn < ROTOR_TIME_TO_MAX_SPEED)
	    {
	      speedCoeff = timeOn/ROTOR_TIME_TO_MAX_SPEED;
	      //std::cout << "timeOn : " << timeOn << std::endl;
	      //std::cout << "time : " << time << std::endl;
	      //std::cout << "timeStart : " << timeStart << std::endl;
	      //std::cout << "mWaitForStart : " << mWaitForStart << std::endl;
	    }
	  else
	    {
	      speedCoeff = 1;
	      mWaitForStart = false;
	      //std::cout << "mWaitForStart : " << mWaitForStart << std::endl;
	    }
	  
	  angle += angleRotSec*ROTOR_MAX_SPEED*speedCoeff;
	  
	  //std::cout << "timeOn : " << timeOn << std::endl;
	}
      else if(!mOnOff && !mWaitForStart && initSimu)
	{
	  initStart = true;
	  mWaitForStop = true;

	  if(initStop)
	    {
	      initStop = false;
	      timeStop = time;
	    }
	  
	  timeOff = time - timeStop;

	  if(timeOff < ROTOR_TIME_TO_MAX_SPEED)
	    {
	      speedCoeff = 1 - (timeOff/ROTOR_TIME_TO_MAX_SPEED);
	      //std::cout << "timeOff : " << timeOff << std::endl;
	      //std::cout << "angle : " << angle << std::endl;
	    }
	  else
	    {
	      speedCoeff = 0;
	      mWaitForStop = false;
	    }
	      
	  angle += angleRotSec*ROTOR_MAX_SPEED*speedCoeff;	    
	}

      mRotSpeed = speedCoeff*ROTOR_MAX_SPEED;
      
      irr::core::vector3df rotation(0, mRotDirection*angle, 0);

      for(int i = 0; i < GetCount(); i++)
	{
	  GetMeshScene(i)->setRotation(rotation);
	}  
    }
  else if(GetType() == "Suction")
    {
      for(int i = 0; i < GetCount() && i < mCountMeshScene && i < SAILS_MAX; i++)
	{
	  if(mSailsScene[i])
	    mSailsScene[i]->setRotation(irr::core::vector3df(0, mBodyAngle, 0));

	  if(mFlapPivot[i])
	    mFlapPivot[i]->setRotation(irr::core::vector3df(0, -mFlapAngle, 0));
	}
    }
}

void Sail::AddFlapMesh(irr::scene::ISceneManager *aSmgr, std::string aMeshFile)
{
  irr::scene::IMesh* flapMesh = aSmgr->getMesh(aMeshFile.c_str());

  if(NULL == flapMesh)
    {
      std::cout << "Flap mesh not found : " << aMeshFile << std::endl;
      return;
    }

  for(int i = 0; i < GetCount() && i < mCountMeshScene && i < SAILS_MAX; i++)
    {
      if(NULL == mSailsScene[i])
	continue;

      mFlapPivot[i] = aSmgr->addEmptySceneNode(mSailsScene[i]);
      mFlapPivot[i]->setPosition(irr::core::vector3df(0, 0, SUCTION_FLAP_PIVOT_Z));

      irr::scene::IMeshSceneNode* flapScene = aSmgr->addMeshSceneNode(flapMesh, mFlapPivot[i], -1, irr::core::vector3df(0, 0, -SUCTION_FLAP_PIVOT_Z));
      flapScene->setMaterialFlag(irr::video::EMF_NORMALIZE_NORMALS, true);

      for(unsigned int mat = 0; mat < flapScene->getMaterialCount(); mat++)
	flapScene->getMaterial(mat).ColorMaterial = irr::video::ECM_DIFFUSE_AND_AMBIENT;
    }
}

void Sail::PrintParams(void)
{
  std::cout << "::::::Sail Parameters::::::" << std::endl;
  std::cout << "Number : " << mSailsCount << std::endl;
  std::cout << "Type : " << mSailsType << std::endl;
  std::cout << "Size : " << mSailsSize << std::endl;

  std::cout << "Position on boat : " << std::endl;
  for(unsigned char i=0;i<mSailsCount;i++)
    {
      std::cout << "Sail no. " << i << " : " << std::endl;
      std::cout << "--> X : " << mSailsPos[i][0] << std::endl;
      std::cout << "--> Y : " << mSailsPos[i][1] << std::endl;
      std::cout << "--> Z : " << mSailsPos[i][2] << std::endl;
      std::cout << "-----------" << std::endl;
    }
  
  std::cout << "::::::::::::" << std::endl;
}


size_t FindClosestIndex(const std::vector<float>& aValue, float aTarget)
{
  size_t best = 0;
  float minDiff = 0;

  if(!aValue.empty())
    minDiff = std::abs(aValue[0] - aTarget);

  for(size_t i = 1; i < aValue.size(); ++i)
    {
      float diff = std::abs(aValue[i] - aTarget);
      if(diff < minDiff)
	{
	  minDiff = diff;
	  best = i;
	}
    }
  return best;
}


float Sail::GetForce(char aAxe, float aStwValue, float aTwsValue, float aTwaValue)
{
  float force = 0;  

  size_t iStw = FindClosestIndex(mStw, aStwValue);
  size_t iTws = FindClosestIndex(mTws, aTwsValue);
  size_t iTwa = FindClosestIndex(mTwa, aTwaValue);

  std::vector<size_t> start = {iStw, iTws, iTwa, 0, 0};
  std::vector<size_t> count = {1, 1, 1, 1, 1};

  if('X' == aAxe)
    {
      nc_get_vara_float(mIdPolarFile, mSailVarX, start.data(), count.data(), &force);
    }
  else if('Y' == aAxe)
    {
      nc_get_vara_float(mIdPolarFile, mSailVarY, start.data(), count.data(), &force);
    }
      
  return force;
}

void Sail::SetSTW(double aSpeedThroughWater)
{
  mSpeedThroughWater = aSpeedThroughWater;
}

void Sail::SetWind(double aTrueWindSpeed, double aApparentWindDir)
{
  mTrueWindSpeed = aTrueWindSpeed;
  mApparentWindDir = aApparentWindDir;
}


void Sail::ComputeT(void)
{
  float sailsForceX = 0, sailsForceY = 0;
  double apparentWindDeg = mApparentWindDir * 180/PI; //mApparentWindDir is in rad [-PI, PI]

  sailsForceX = GetForce('X', mSpeedThroughWater, mTrueWindSpeed * MPS_TO_KTS, fabs(apparentWindDeg));
  sailsForceY = GetForce('Y', mSpeedThroughWater, mTrueWindSpeed * MPS_TO_KTS, fabs(apparentWindDeg));

  if(GetType() == "Suction")
    {
      float efficiency = GetSuctionEfficiency(apparentWindDeg);
      sailsForceX *= efficiency;
      sailsForceY *= efficiency;
    }
  //Starboard wind
  else if(apparentWindDeg >= 30 && apparentWindDeg <= 180)
    {
      //rot right
      if(mRotDirection == 1)
	{
	  sailsForceX *= -1;
	  sailsForceY *= -1;
	}
    }
  //Port wind
  else if(apparentWindDeg <= -30 && apparentWindDeg >= -180)
    {
      //rot left
      if(mRotDirection == -1)
	{
	  sailsForceX *= -1;
	  sailsForceY *= -1;
	}
    }

  
  mT << sailsForceX*1000, sailsForceY*1000, 0;
}

Eigen::Vector3d& Sail::getT(void)
{
  return mT;
}
