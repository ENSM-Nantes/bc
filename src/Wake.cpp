#include <algorithm>
#include <cmath>
#include <cstdlib>
#include "Wake.hpp"
#include "OwnShip.hpp"
#include "Water.hpp"

static const unsigned int HULL_STATIONS = 32;
static const unsigned int TRAIL_ROWS = 96;
static const unsigned int TRAIL_COLS = 9;
static const unsigned int BOW_ROWS = 40;
static const unsigned int BOW_COLS = 6;
static const unsigned int TEXTURE_SIZE = 512;
static const float TRAIL_LIFE = 150;
static const float FOAM_MIN_SPEED = 0.5;
static const float FOAM_FULL_SPEED = 8;
static const float FOAM_RAISE = 0.08;
static const float TEXTURE_COS = 0.857;
static const float TEXTURE_SIN = 0.515;
static const unsigned int SPRAY_MAX = 300;
static const unsigned int SPRAY_TEXTURE_SIZE = 64;
static const float SPRAY_RATE = 240;
static const float SPRAY_MIN_SPEED = 3;
static const float SPRAY_FULL_SPEED = 9;
static const float GRAVITY = 9.81;

Wake::Wake(irr::scene::ISceneManager* aSmgr, OwnShip* aOwnShip, Water* aWater)
  : irr::scene::ISceneNode(aSmgr->getRootSceneNode(), aSmgr)
{
  mOwnShip = aOwnShip;
  mWater = aWater;
  mTrailAttached = false;
  mTravelled = 0;
  mTideHeight = 0;
  mFoamColour = irr::video::SColor(255, 255, 255, 255);

  FindWaterline();
  mTrailLength = irr::core::clamp(3 * (mBowZ - mSternZ), 25.0f, 600.0f);
  mSeed = rand();
  mRandom = mSeed;
  mSprayDue = 0;
  mBowWave = 0;
  mBurst = 0;

  mFoamMaterial.setTexture(0, CreateFoamTexture());
  mFoamMaterial.MaterialType = irr::video::EMT_ONETEXTURE_BLEND;
  mFoamMaterial.MaterialTypeParam = irr::video::pack_textureBlendFunc(irr::video::EBF_SRC_ALPHA, irr::video::EBF_ONE_MINUS_SRC_ALPHA, irr::video::EMFN_MODULATE_1X, irr::video::EAS_TEXTURE | irr::video::EAS_VERTEX_COLOR);
  mFoamMaterial.Lighting = false;
  mFoamMaterial.FogEnable = true;
  mFoamMaterial.BackfaceCulling = false;
  mFoamMaterial.ZWriteEnable = irr::video::EZW_OFF;
  mFoamMaterial.PolygonOffsetDepthBias = -4;
  mFoamMaterial.PolygonOffsetSlopeScale = -1;

  mSprayMaterial = mFoamMaterial;
  mSprayMaterial.setTexture(0, CreateSprayTexture());
  mSprayMaterial.PolygonOffsetDepthBias = 0;
  mSprayMaterial.PolygonOffsetSlopeScale = 0;

  mSpray.reserve(SPRAY_MAX);
  mSprayVertices.resize(4 * SPRAY_MAX);

  for(unsigned int i = 0; i < SPRAY_MAX; i++)
    for(unsigned int corner : {0, 1, 2, 0, 2, 3})
      mSprayIndices.push_back(4 * i + corner);

  mTrailMesh = CreateStrip(TRAIL_ROWS, TRAIL_COLS);
  mBowMesh[0] = CreateStrip(BOW_ROWS, BOW_COLS);
  mBowMesh[1] = CreateStrip(BOW_ROWS, BOW_COLS);

  setAutomaticCulling(irr::scene::EAC_OFF);
}

Wake::~Wake()
{
  mTrailMesh->drop();
  mBowMesh[0]->drop();
  mBowMesh[1]->drop();
}

void Wake::FindWaterline(void)
{
  irr::scene::IMeshSceneNode* shipNode = mOwnShip->getSceneNode();
  irr::scene::IMesh* mesh = shipNode->getMesh();
  float scale = shipNode->getScale().Y;
  float level = -mOwnShip->getHeightCorrection() / scale;
  std::vector<irr::core::line2df> cuts;
  float length = mOwnShip->getLength();

  mBreadth = mOwnShip->getBreadth();
  mBowZ = length / 2;
  mSternZ = -length / 2;
  mHalfBreadth.assign(HULL_STATIONS + 1, -1);

  for(unsigned int b = 0; b < mesh->getMeshBufferCount(); b++)
    {
      irr::scene::IMeshBuffer* buffer = mesh->getMeshBuffer(b);
      bool is32Bit = (irr::video::EIT_32BIT == buffer->getIndexType());

      for(unsigned int i = 0; i + 2 < buffer->getIndexCount(); i += 3)
	{
	  irr::core::vector3df v[3];
	  irr::core::vector2df hit[2];
	  unsigned int hits = 0;

	  for(unsigned int k = 0; k < 3; k++)
	    {
	      unsigned int index = is32Bit ? ((const irr::u32*)buffer->getIndices())[i + k] : buffer->getIndices()[i + k];
	      v[k] = buffer->getPosition(index);
	    }

	  for(unsigned int k = 0; k < 3 && hits < 2; k++)
	    {
	      const irr::core::vector3df& from = v[k];
	      const irr::core::vector3df& to = v[(k + 1) % 3];

	      if((from.Y < level) != (to.Y < level))
		{
		  irr::core::vector3df point = from + (to - from) * ((level - from.Y) / (to.Y - from.Y));
		  hit[hits++] = irr::core::vector2df(point.X, point.Z) * scale;
		}
	    }

	  if(2 == hits)
	    cuts.push_back(irr::core::line2df(hit[0], hit[1]));
	}
    }

  if(!cuts.empty())
    {
      float bow = -1e9, stern = 1e9;

      for(const irr::core::line2df& cut : cuts)
	{
	  bow = std::max(bow, std::max(cut.start.Y, cut.end.Y));
	  stern = std::min(stern, std::min(cut.start.Y, cut.end.Y));
	}

      if(bow - stern > 0.5 * length)
	{
	  float step = (bow - stern) / HULL_STATIONS;

	  mBowZ = bow;
	  mSternZ = stern;

	  for(const irr::core::line2df& cut : cuts)
	    {
	      unsigned int samples = 1 + (unsigned int)(2 * fabs(cut.end.Y - cut.start.Y) / step);

	      for(unsigned int s = 0; s <= samples; s++)
		{
		  irr::core::vector2df point = cut.start + (cut.end - cut.start) * ((float)s / samples);
		  unsigned int station = (unsigned int)((bow - point.Y) / step + 0.5);
		  station = std::min(station, HULL_STATIONS);
		  mHalfBreadth[station] = std::max(mHalfBreadth[station], (float)fabs(point.X));
		}
	    }
	}
    }

  bool found = (*std::max_element(mHalfBreadth.begin(), mHalfBreadth.end()) > 0);

  for(unsigned int s = 0; s <= HULL_STATIONS; s++)
    {
      if(!found)
	{
	  float fromBow = std::min(1.0f, (float)s / (0.3f * HULL_STATIONS));
	  mHalfBreadth[s] = 0.5 * mBreadth * sqrt(1 - (1 - fromBow) * (1 - fromBow));
	}
      else if(mHalfBreadth[s] < 0)
	{
	  mHalfBreadth[s] = (s > 0) ? mHalfBreadth[s - 1] : 0;
	}
    }

  mBreadth = 2 * *std::max_element(mHalfBreadth.begin(), mHalfBreadth.end());
}

float Wake::Noise(float aPosition, unsigned int aChannel) const
{
  float cell = floor(aPosition);
  float t = aPosition - cell;
  float value[2];

  for(unsigned int i = 0; i < 2; i++)
    {
      unsigned int hash = ((unsigned int)(int)cell + i) * 374761393u + aChannel * 668265263u + mSeed;
      hash = (hash ^ (hash >> 13)) * 1274126177u;
      hash ^= hash >> 16;
      value[i] = (hash & 0xFFFF) / 32767.5f - 1;
    }

  t = t * t * (3 - 2 * t);
  return value[0] * (1 - t) + value[1] * t;
}

float Wake::Random(float aMin, float aMax)
{
  mRandom = mRandom * 1664525u + 1013904223u;
  return aMin + (aMax - aMin) * (mRandom >> 16) / 65535.0f;
}

irr::video::ITexture* Wake::CreateSprayTexture(void)
{
  irr::video::IVideoDriver* driver = SceneManager->getVideoDriver();
  std::vector<float> cover(2 * SPRAY_TEXTURE_SIZE * SPRAY_TEXTURE_SIZE, 0);

  for(unsigned int tile = 0; tile < 2; tile++)
    for(unsigned int blob = 0; blob < 26; blob++)
      {
	float angle = Random(0, 2 * irr::core::PI);
	float radius = tile ? Random(1.2f, 3.2f) : Random(5, 12);
	float away = sqrt(Random(0, 1)) * (SPRAY_TEXTURE_SIZE / 2 - 2 - radius);
	float centreX = SPRAY_TEXTURE_SIZE / 2 + away * cos(angle);
	float centreY = SPRAY_TEXTURE_SIZE / 2 + away * sin(angle);
	float weight = tile ? 1.0f : 0.3f;

	for(unsigned int y = 0; y < SPRAY_TEXTURE_SIZE; y++)
	  for(unsigned int x = 0; x < SPRAY_TEXTURE_SIZE; x++)
	    {
	      float dx = (x + 0.5f - centreX) / radius, dy = (y + 0.5f - centreY) / radius;
	      cover[(y * 2 + tile) * SPRAY_TEXTURE_SIZE + x] += weight * std::max(0.0f, 1 - dx * dx - dy * dy);
	    }
      }

  irr::video::IImage* image = driver->createImage(irr::video::ECF_A8R8G8B8, irr::core::dimension2d<irr::u32>(2 * SPRAY_TEXTURE_SIZE, SPRAY_TEXTURE_SIZE));

  for(unsigned int y = 0; y < SPRAY_TEXTURE_SIZE; y++)
    for(unsigned int x = 0; x < 2 * SPRAY_TEXTURE_SIZE; x++)
      image->setPixel(x, y, irr::video::SColor((irr::u32)(255 * std::min(1.0f, cover[y * 2 * SPRAY_TEXTURE_SIZE + x])), 255, 255, 255));

  irr::video::ITexture* texture = driver->addTexture("wakeSpray", image);
  image->drop();

  return texture;
}

irr::video::ITexture* Wake::CreateFoamTexture(void)
{
  irr::video::IVideoDriver* driver = SceneManager->getVideoDriver();
  std::vector<float> noise(TEXTURE_SIZE * TEXTURE_SIZE, 0);
  unsigned int seed = 12345;
  float amplitude = 0.5;

  for(unsigned int cells = 8; cells <= 256; cells *= 2)
    {
      std::vector<float> grid(cells * cells);

      for(float& value : grid)
	{
	  seed = seed * 1664525u + 1013904223u;
	  value = (seed >> 16) / 65535.0f;
	}

      for(unsigned int y = 0; y < TEXTURE_SIZE; y++)
	for(unsigned int x = 0; x < TEXTURE_SIZE; x++)
	  {
	    float gx = (float)x * cells / TEXTURE_SIZE;
	    float gy = (float)y * cells / TEXTURE_SIZE;
	    unsigned int x0 = (unsigned int)gx, y0 = (unsigned int)gy;
	    unsigned int x1 = (x0 + 1) % cells, y1 = (y0 + 1) % cells;
	    float fx = gx - x0, fy = gy - y0;

	    fx = fx * fx * (3 - 2 * fx);
	    fy = fy * fy * (3 - 2 * fy);

	    noise[y * TEXTURE_SIZE + x] += amplitude *
	      ((grid[y0 * cells + x0] * (1 - fx) + grid[y0 * cells + x1] * fx) * (1 - fy) +
	       (grid[y1 * cells + x0] * (1 - fx) + grid[y1 * cells + x1] * fx) * fy);
	  }

      amplitude *= 0.65;
    }

  std::vector<float> sorted(noise);
  std::sort(sorted.begin(), sorted.end());
  float low = sorted[sorted.size() / 4];
  float high = sorted[sorted.size() * 9 / 10];

  irr::video::IImage* image = driver->createImage(irr::video::ECF_A8R8G8B8, irr::core::dimension2d<irr::u32>(TEXTURE_SIZE, TEXTURE_SIZE));

  for(unsigned int y = 0; y < TEXTURE_SIZE; y++)
    for(unsigned int x = 0; x < TEXTURE_SIZE; x++)
      {
	float foam = irr::core::clamp((noise[y * TEXTURE_SIZE + x] - low) / (high - low), 0.0f, 1.0f);
	image->setPixel(x, y, irr::video::SColor((irr::u32)(255 * foam), 255, 255, 255));
      }

  irr::video::ITexture* texture = driver->addTexture("wakeFoam", image);
  image->drop();

  return texture;
}

irr::scene::SMeshBuffer* Wake::CreateStrip(unsigned int aRows, unsigned int aCols)
{
  irr::scene::SMeshBuffer* buffer = new irr::scene::SMeshBuffer();

  for(unsigned int i = 0; i < aRows * aCols; i++)
    buffer->Vertices.push_back(irr::video::S3DVertex(irr::core::vector3df(0, 0, 0), irr::core::vector3df(0, 1, 0), irr::video::SColor(0, 255, 255, 255), irr::core::vector2df(0, 0)));

  for(unsigned int r = 0; r + 1 < aRows; r++)
    for(unsigned int c = 0; c + 1 < aCols; c++)
      {
	irr::u16 i = r * aCols + c;

	buffer->Indices.push_back(i);
	buffer->Indices.push_back(i + aCols);
	buffer->Indices.push_back(i + 1);
	buffer->Indices.push_back(i + 1);
	buffer->Indices.push_back(i + aCols);
	buffer->Indices.push_back(i + aCols + 1);
      }

  return buffer;
}

void Wake::SetVertex(irr::scene::SMeshBuffer* aBuffer, unsigned int aIndex, irr::core::vector2df aPos, float aU, float aV, float aAlpha, float aRaise)
{
  irr::video::S3DVertex& vertex = aBuffer->Vertices[aIndex];

  vertex.Pos.set(aPos.X, mTideHeight + mWater->getWaveHeight(aPos.X, aPos.Y) + FOAM_RAISE + aRaise, aPos.Y);
  vertex.TCoords.set(aU, aV);
  vertex.Color = mFoamColour;
  vertex.Color.setAlpha((irr::u32)(255 * irr::core::clamp(aAlpha, 0.0f, 1.0f)));
}

void Wake::update(float aDeltaTime, float aTideHeight, irr::core::vector2df aStream, irr::core::vector2df aWind)
{
  irr::core::vector3df position = mOwnShip->getPosition();
  irr::core::vector2df shipPos(position.X, position.Z);
  float heading = mOwnShip->getHeading();
  irr::core::vector2df ahead(sin(heading), cos(heading));
  irr::core::vector2df side(cos(heading), -sin(heading));
  float speed = mOwnShip->getSpeedThroughWater();
  float strength = irr::core::clamp((speed - FOAM_MIN_SPEED) / (FOAM_FULL_SPEED - FOAM_MIN_SPEED), 0.0f, 1.0f);
  irr::video::SColorf ambient = SceneManager->getAmbientLight();

  strength = sqrt(strength);
  mTideHeight = aTideHeight;
  mTravelled += std::max(0.0f, speed) * aDeltaTime;
  mFoamColour = irr::video::SColorf(ambient.r, ambient.g, ambient.b).toSColor();

  UpdateTrail(aDeltaTime, aStream, shipPos + ahead * (mSternZ + 0.02f * (mBowZ - mSternZ)), side, strength);
  BuildTrail();
  BuildBow(shipPos, ahead, side, strength);
  UpdateSpray(aDeltaTime, shipPos, ahead, side, speed, aStream, aWind);
}

void Wake::UpdateSpray(float aDeltaTime, irr::core::vector2df aShipPos, irr::core::vector2df aAhead, irr::core::vector2df aSide, float aSpeed, irr::core::vector2df aStream, irr::core::vector2df aWind)
{
  if(aDeltaTime <= 0)
    return;

  for(unsigned int i = 0; i < mSpray.size();)
    {
      sSprayDrop& drop = mSpray[i];
      float drag = 1 - exp(-(drop.isMist ? 1.5f : 0.4f) * aDeltaTime);

      drop.age += aDeltaTime;
      drop.speed.X += (aWind.X - drop.speed.X) * drag;
      drop.speed.Z += (aWind.Y - drop.speed.Z) * drag;
      drop.speed.Y -= GRAVITY * (drop.isMist ? 0.7f : 1.0f) * aDeltaTime;
      drop.pos += drop.speed * aDeltaTime;

      if(drop.age >= drop.life || drop.pos.Y < mTideHeight + mWater->getWaveHeight(drop.pos.X, drop.pos.Z) - drop.size)
	{
	  drop = mSpray.back();
	  mSpray.pop_back();
	}
      else
	{
	  i++;
	}
    }

  irr::core::vector2df bow = aShipPos + aAhead * mBowZ;
  float wave = mWater->getWaveHeight(bow.X, bow.Y);
  float rise = (wave - mBowWave) / aDeltaTime;
  float force = irr::core::clamp((aSpeed - SPRAY_MIN_SPEED) / (SPRAY_FULL_SPEED - SPRAY_MIN_SPEED), 0.0f, 1.0f);

  mBowWave = wave;
  mBurst = std::max(mBurst * exp(-2.5f * aDeltaTime), irr::core::clamp((rise - 0.4f) / 2, 0.0f, 1.0f));

  if(force <= 0)
    {
      mSprayDue = 0;
      return;
    }

  mSprayDue += SPRAY_RATE * (0.25f + 0.35f * force + 0.8f * mBurst) * std::min(1.0f, 4 * force) * aDeltaTime;

  for(; mSprayDue >= 1; mSprayDue--)
    if(mSpray.size() < SPRAY_MAX)
      EmitSpray(aShipPos, aAhead, aSide, aSpeed, force, aStream);
}

void Wake::EmitSpray(irr::core::vector2df aShipPos, irr::core::vector2df aAhead, irr::core::vector2df aSide, float aSpeed, float aForce, irr::core::vector2df aStream)
{
  sSprayDrop drop;
  float scale = sqrt(mBreadth);
  float aft = Random(0, 1) * Random(0, 1) * 0.15f;
  float station = aft * HULL_STATIONS;
  unsigned int s = (unsigned int)station;
  float hull = mHalfBreadth[s] + (mHalfBreadth[s + 1] - mHalfBreadth[s]) * (station - s);
  float port = (Random(0, 1) < 0.5f) ? -1 : 1;
  float height = 0.8f * scale * (0.3f + 0.7f * aForce) * (1 + 1.2f * mBurst) * (1 - 3 * aft) * Random(0.2f, 1);
  float up = sqrt(2 * GRAVITY * height);
  float out = up * Random(0.4f, 1);
  float carried = aSpeed * Random(0.5f, 0.9f);

  irr::core::vector2df pos = aShipPos + aAhead * (mBowZ - aft * (mBowZ - mSternZ)) + aSide * (port * (hull + 0.1f * scale));
  irr::core::vector2df speed = aAhead * carried + aSide * (port * out) + aStream;

  drop.isMist = (Random(0, 1) < 0.45f);
  drop.pos.set(pos.X, mTideHeight + mWater->getWaveHeight(pos.X, pos.Y), pos.Y);
  drop.speed.set(speed.X, up, speed.Y);
  drop.age = 0;
  drop.life = 2.4f * up / GRAVITY;
  drop.size = scale * (drop.isMist ? Random(0.18f, 0.32f) : Random(0.14f, 0.26f));
  drop.alpha = (drop.isMist ? 0.8f : 1.0f) * (0.6f + 0.4f * aForce);

  mSpray.push_back(drop);
}

void Wake::RenderSpray(void)
{
  irr::scene::ICameraSceneNode* camera = SceneManager->getActiveCamera();

  if(mSpray.empty() || !camera)
    return;

  const irr::core::matrix4& view = camera->getViewMatrix();
  irr::core::vector3df right(view[0], view[4], view[8]);
  irr::core::vector3df up(view[1], view[5], view[9]);

  for(unsigned int i = 0; i < mSpray.size(); i++)
    {
      const sSprayDrop& drop = mSpray[i];
      float life = drop.age / drop.life;
      float size = drop.size * (1 + (drop.isMist ? 2.0f : 1.0f) * life);
      float left = drop.isMist ? 0.0f : 0.5f;
      irr::video::SColor colour = mFoamColour;

      colour.setAlpha((irr::u32)(255 * drop.alpha * std::min(1.0f, 10 * life) * (1 - life * life)));

      for(unsigned int corner = 0; corner < 4; corner++)
	{
	  float x = (1 == corner || 2 == corner) ? 1 : -1;
	  float y = (corner < 2) ? 1 : -1;
	  irr::video::S3DVertex& vertex = mSprayVertices[4 * i + corner];

	  vertex.Pos = drop.pos + right * (x * size) + up * (y * size);
	  vertex.TCoords.set(left + 0.25f * (1 + x), 0.5f * (1 - y));
	  vertex.Color = colour;
	}
    }

  irr::video::IVideoDriver* driver = SceneManager->getVideoDriver();
  driver->setMaterial(mSprayMaterial);
  driver->drawIndexedTriangleList(mSprayVertices.data(), 4 * mSpray.size(), mSprayIndices.data(), 2 * mSpray.size());
}

void Wake::UpdateTrail(float aDeltaTime, irr::core::vector2df aStream, irr::core::vector2df aStern, irr::core::vector2df aSide, float aStrength)
{
  float length = mBowZ - mSternZ;
  float spacing = mTrailLength / (TRAIL_ROWS - 4);

  for(sTrailPoint& point : mTrail)
    {
      point.pos += aStream * aDeltaTime;
      point.age += aDeltaTime;
    }

  if(!mTrail.empty() && mTrailAttached && (mTrail.front().pos - aStern).getLength() > 2 * length + 50)
    {
      mTrail.clear();
      mTrailAttached = false;
    }

  if(aStrength > 0)
    {
      sTrailPoint head = {aStern, aSide, 0, aStrength, mTravelled};

      if(mTrailAttached && !mTrail.empty())
	mTrail.front() = head;
      else
	mTrail.push_front(head);

      if(mTrail.size() < 2 || (mTrail[0].pos - mTrail[1].pos).getLength() > spacing)
	mTrail.push_front(head);

      mTrailAttached = true;
    }
  else
    {
      mTrailAttached = false;
    }

  while(mTrail.size() > TRAIL_ROWS || (!mTrail.empty() && (mTrail.back().age > TRAIL_LIFE || mTravelled - mTrail.back().distance > mTrailLength)))
    mTrail.pop_back();
}

void Wake::BuildTrail(void)
{
  static const float profile[TRAIL_COLS] = {0, 0.75, 0.6, 0.8, 1, 0.8, 0.6, 0.75, 0};
  float texture = irr::core::clamp(2 * mBreadth, 12.0f, 50.0f);
  float wrapU = mTrail.empty() ? 0 : floor(mTrail.front().distance * TEXTURE_COS / texture);
  float wrapV = mTrail.empty() ? 0 : floor(mTrail.front().distance * TEXTURE_SIN / texture);
  float sternHalf = std::max(0.35f * mBreadth, mHalfBreadth[HULL_STATIONS - 1]);

  for(unsigned int r = 0; r < TRAIL_ROWS && !mTrail.empty(); r++)
    {
      bool valid = (r < mTrail.size());
      const sTrailPoint& point = valid ? mTrail[r] : mTrail.back();
      float life = irr::core::clamp(std::max(point.age / TRAIL_LIFE, (mTravelled - point.distance) / mTrailLength), 0.0f, 1.0f);
      float fade = pow(1 - life, 1.5f);
      float spread = sqrt(life);
      float along = point.distance / mBreadth;
      float sway = mBreadth * spread * (0.5f * Noise(along / 5, 0) + 0.25f * Noise(along / 2, 1));
      float half = sternHalf * (1 + spread);
      float halfSide[2] = {half * (1 + 0.6f * spread * Noise(along / 1.5f, 2)), half * (1 + 0.6f * spread * Noise(along / 1.5f, 3))};

      for(unsigned int c = 0; c < TRAIL_COLS; c++)
	{
	  float across = 2.0f * c / (TRAIL_COLS - 1) - 1;
	  float out = across * halfSide[across > 0];
	  float patch = irr::core::clamp(1 + 1.8f * spread * (Noise(along / 0.8f, 4 + c) - 0.1f), 0.0f, 1.5f);

	  SetVertex(mTrailMesh, r * TRAIL_COLS + c, point.pos + point.side * (sway + out),
		    (point.distance * TEXTURE_COS - out * TEXTURE_SIN) / texture - wrapU,
		    (point.distance * TEXTURE_SIN + out * TEXTURE_COS) / texture - wrapV,
		    valid ? point.strength * fade * profile[c] * patch : 0, 0);
	}
    }

  mTrailMesh->setDirty(irr::scene::EBT_VERTEX);
}

void Wake::BuildBow(irr::core::vector2df aShipPos, irr::core::vector2df aAhead, irr::core::vector2df aSide, float aStrength)
{
  static const float profile[BOW_COLS] = {1, 1, 0.9, 0.7, 0.8, 0};
  float length = mBowZ - mSternZ;
  float texture = irr::core::clamp(mBreadth, 6.0f, 25.0f);
  float flow = mTravelled / texture;

  flow -= floor(flow);

  for(unsigned int r = 0; r < BOW_ROWS; r++)
    {
      float t = (float)r / (BOW_ROWS - 1);
      float aft = t * t * length;
      float station = std::min(aft / length * HULL_STATIONS, (float)HULL_STATIONS - 0.001f);
      unsigned int s = (unsigned int)station;
      float hull = mHalfBreadth[s] + (mHalfBreadth[s + 1] - mHalfBreadth[s]) * (station - s);
      float width = aStrength * (0.1f * mBreadth + 0.7f * mBreadth * (1 - exp(-3 * aft / length)));
      float along = std::min(1.0f, 12 * t + 0.4f) * (0.5f + 0.5f * exp(-4 * aft / length)) * std::min(1.0f, 8 * (1 - t));
      float crest = aStrength * 0.12f * sqrt(mBreadth) * std::min(1.0f, 12 * t) * exp(-8 * aft / length);

      for(unsigned int c = 0; c < BOW_COLS; c++)
	{
	  float across = (float)c / (BOW_COLS - 1);
	  float out = std::max(0.0f, hull - 0.03f * mBreadth) + across * (width + 0.03f * mBreadth);
	  float ahead = mBowZ + 0.01f * length * aStrength * (1 - t) - aft;

	  for(unsigned int i = 0; i < 2; i++)
	    SetVertex(mBowMesh[i], r * BOW_COLS + c, aShipPos + aAhead * ahead + aSide * (i ? -out : out),
		      flow - aft / texture, out / texture + 0.37f * i,
		      aStrength * along * profile[c], crest * (1 - across));
	}
    }

  mBowMesh[0]->setDirty(irr::scene::EBT_VERTEX);
  mBowMesh[1]->setDirty(irr::scene::EBT_VERTEX);
}

void Wake::moveNode(float aDeltaX, float aDeltaY, float aDeltaZ)
{
  for(sTrailPoint& point : mTrail)
    point.pos += irr::core::vector2df(aDeltaX, aDeltaZ);

  for(sSprayDrop& drop : mSpray)
    drop.pos += irr::core::vector3df(aDeltaX, aDeltaY, aDeltaZ);

  for(irr::scene::SMeshBuffer* buffer : {mTrailMesh, mBowMesh[0], mBowMesh[1]})
    {
      for(unsigned int i = 0; i < buffer->Vertices.size(); i++)
	buffer->Vertices[i].Pos += irr::core::vector3df(aDeltaX, aDeltaY, aDeltaZ);

      buffer->setDirty(irr::scene::EBT_VERTEX);
    }
}

void Wake::OnRegisterSceneNode()
{
  if(IsVisible && mOwnShip->getSceneNode()->isVisible())
    SceneManager->registerNodeForRendering(this, irr::scene::ESNRP_TRANSPARENT_EFFECT);

  ISceneNode::OnRegisterSceneNode();
}

void Wake::render()
{
  irr::video::IVideoDriver* driver = SceneManager->getVideoDriver();

  driver->setMaterial(mFoamMaterial);
  driver->setTransform(irr::video::ETS_WORLD, irr::core::IdentityMatrix);

  if(!mTrail.empty())
    driver->drawMeshBuffer(mTrailMesh);

  if(mTrailAttached)
    {
      driver->drawMeshBuffer(mBowMesh[0]);
      driver->drawMeshBuffer(mBowMesh[1]);
    }

  RenderSpray();
}

const irr::core::aabbox3d<irr::f32>& Wake::getBoundingBox() const {return mBox;}
irr::u32 Wake::getMaterialCount() const {return 1;}
irr::video::SMaterial& Wake::getMaterial(irr::u32 aIndex) {return mFoamMaterial;}
