#ifndef __WAKE_HPP_INCLUDED__
#define __WAKE_HPP_INCLUDED__

#include <deque>
#include <vector>
#include "irrlicht.h"

class OwnShip;
class Water;

class Wake : public irr::scene::ISceneNode
{
public:

  Wake(irr::scene::ISceneManager* aSmgr, OwnShip* aOwnShip, Water* aWater);
  virtual ~Wake();

  void update(float aDeltaTime, float aTideHeight, irr::core::vector2df aStream, irr::core::vector2df aWind);
  void moveNode(float aDeltaX, float aDeltaY, float aDeltaZ);

  virtual void OnRegisterSceneNode();
  virtual void render();
  virtual const irr::core::aabbox3d<irr::f32>& getBoundingBox() const;
  virtual irr::u32 getMaterialCount() const;
  virtual irr::video::SMaterial& getMaterial(irr::u32 aIndex);

private:

  struct sTrailPoint
  {
    irr::core::vector2df pos;
    irr::core::vector2df side;
    float age;
    float strength;
    float distance;
  };

  struct sSprayDrop
  {
    irr::core::vector3df pos;
    irr::core::vector3df speed;
    float age;
    float life;
    float size;
    float alpha;
    bool isMist;
  };

  void FindWaterline(void);
  float Noise(float aPosition, unsigned int aChannel) const;
  float Random(float aMin, float aMax);
  irr::video::ITexture* CreateFoamTexture(void);
  irr::video::ITexture* CreateSprayTexture(void);
  irr::scene::SMeshBuffer* CreateStrip(unsigned int aRows, unsigned int aCols);
  void SetVertex(irr::scene::SMeshBuffer* aBuffer, unsigned int aIndex, irr::core::vector2df aPos, float aU, float aV, float aAlpha, float aRaise);
  void UpdateTrail(float aDeltaTime, irr::core::vector2df aStream, irr::core::vector2df aStern, irr::core::vector2df aSide, float aStrength);
  void BuildTrail(void);
  void BuildBow(irr::core::vector2df aShipPos, irr::core::vector2df aAhead, irr::core::vector2df aSide, float aStrength);
  void UpdateSpray(float aDeltaTime, irr::core::vector2df aShipPos, irr::core::vector2df aAhead, irr::core::vector2df aSide, float aSpeed, irr::core::vector2df aStream, irr::core::vector2df aWind);
  void EmitSpray(irr::core::vector2df aShipPos, irr::core::vector2df aAhead, irr::core::vector2df aSide, float aSpeed, float aForce, irr::core::vector2df aStream);
  void RenderSpray(void);

  OwnShip* mOwnShip;
  Water* mWater;

  irr::video::SMaterial mFoamMaterial;
  irr::video::SMaterial mSprayMaterial;
  irr::scene::SMeshBuffer* mTrailMesh;
  irr::scene::SMeshBuffer* mBowMesh[2];
  irr::core::aabbox3d<irr::f32> mBox;

  std::vector<float> mHalfBreadth;
  float mBowZ;
  float mSternZ;
  float mBreadth;
  float mTrailLength;
  unsigned int mSeed;
  unsigned int mRandom;

  std::deque<sTrailPoint> mTrail;
  bool mTrailAttached;
  float mTravelled;
  float mTideHeight;
  irr::video::SColor mFoamColour;

  std::vector<sSprayDrop> mSpray;
  std::vector<irr::video::S3DVertex> mSprayVertices;
  std::vector<irr::u16> mSprayIndices;
  float mSprayDue;
  float mBowWave;
  float mBurst;
};

#endif
