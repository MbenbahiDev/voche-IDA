# Shared contract: trust labels, 4 tags, reports and private files

What every public block has in common. Developer 2 (Philip) provides it, Developer 1 (Gideon) uses it on cards, topic pages, search, guides, reviews and trials.

Changes go through a pull request reviewed by both of us, and update these together:

| What | Backend | Frontend |
|---|---|---|
| Labels and tags | `backend/app/schemas/blocks.py` | `frontend/src/types/blocks.ts` |
| Reports | `backend/app/schemas/moderation.py` | `frontend/src/types/blocks.ts` |
| Report values in the database | `007_content_moderation.sql` and `schema.sql` | |
| Private file links | `backend/app/services/storage_service.py`, `backend/app/schemas/files.py` | `frontend/src/lib/privateLinks.ts` |

## 1. Trust label

One per block, in a `trust_label` column. The platform sets it; never accept it from the user.

| Value | Shown as | Colour | Default for |
|---|---|---|---|
| `verified_health_worker` | Verified health worker | Teal | Clinical observations |
| `verified_organisation` | Verified organisation | Blue | Organisations, once Security approves them |
| `lived_experience` | Lived experience | Coral | Stories, experience reviews |
| `expert_reviewed` | Expert reviewed | Purple | Guides, treatments, courses, and trials after a review |
| `sponsored` | Sponsored | Amber | Anything a company funds |
| `automated_feed` | Automated feed | Grey | Imported trials and funding calls |

In a migration:

```sql
trust_label VARCHAR(40) NOT NULL DEFAULT 'expert_reviewed',
CONSTRAINT check_guide_trust_label CHECK (trust_label IN (
    'verified_health_worker', 'verified_organisation', 'lived_experience',
    'expert_reviewed', 'sponsored', 'automated_feed'
))
```

On a card or page:

```tsx
import { TrustBadge } from '../components/blocks/TrustBadge';

<TrustBadge label={guide.trust_label} />
```

It has the icon, text and colours for light and dark mode. Please don't restyle it, so it looks the same everywhere.

## 2. The 4 tags

| Tag | Where | Values |
|---|---|---|
| Topic | `block_topics` (`block_type`, `block_id`, `topic_id`), `topic_ids` in the API | Rows of `topics` |
| Place | `place_codes TEXT[]` | ISO 3166 codes or regions: `KE`, `US-CA`, `EAST_AFRICA`. Empty means anywhere |
| Language | `language VARCHAR(10)` | `en`, `fr`, `es`, `ar` |
| Audience | `audience VARCHAR(20)` | `patient` (with caregivers), `health_worker`, `researcher`, `corporate`, `everyone` |

Requests call their audience column `target_audience`, as in the database design; the API still calls it `audience`.

Extend these in your schemas. They check the values, put place codes in capitals and remove repeats:

```python
from app.schemas.blocks import BlockLabels, BlockTags

class CreateGuideRequest(BlockTags):      # the 4 tags
    title: str

class GuideResponse(BlockLabels):         # the 4 tags + trust_label
    id: UUID
    title: str
```

In a migration:

```sql
place_codes TEXT[] NOT NULL DEFAULT '{}',
language VARCHAR(10) NOT NULL DEFAULT 'en' CHECK (language IN ('en', 'fr', 'es', 'ar')),
audience VARCHAR(20) NOT NULL DEFAULT 'everyone'
    CHECK (audience IN ('patient', 'health_worker', 'researcher', 'corporate', 'everyone'))
```

## 3. Reports

`POST /api/v1/moderation/reports` (login required)

```json
{
  "target_type": "trial",
  "target_id": "3f0c...",
  "reason": "side_effect",
  "description": "Optional, up to 2000 characters"
}
```

| Answer | Meaning |
|---|---|
| 201 | Sent to the moderation queue |
| 400 `NOT_REPORTABLE` | This type has no table yet (see below) |
| 400 `OWN_ACCOUNT` | You can't report yourself |
| 404 | It doesn't exist, or isn't public |
| 409 | You already reported it |
| 422 | Unknown type or reason |

**Reasons:** `misinformation`, `harassment`, `spam`, `medical_advice`, `side_effect`, `self_harm`, `inappropriate_content`, `other`. Self-harm goes to the top of the queue and alerts the admins; side effects come next.

**Types that work now:** `post`, `comment`, `resource`, `user`, `organisation`, `trial`, `event`.

**Types reserved for later:** `treatment`, `guide`, `output`, `story`, `experience_review`, `question`, `answer`, `course`, `funding_call`, `request`, `message`, `group`.

When you create one of those tables, add one entry to `REPORTABLE` in `backend/app/models/moderation_model.py`. That is all the API needs. To filter the admin queue by it, also add a line to `CONTENT_FILTERS` in `frontend/src/pages/Admin/ModerationQueue.tsx`.

```python
"guide": Reportable(
    """
    SELECT id AS target_id, created_by AS author_id, title, body_markdown AS content, TRUE AS visible
    FROM guides WHERE id = ANY($1::uuid[])
    """,
    link="/guides/{id}",
),
```

On a page:

```tsx
import { ReportButton } from '../components/blocks/ReportButton';

<ReportButton type="trial" id={trial.trial_id} />
<ReportButton type="guide" id={guide.id} iconOnly />   {/* small cards */}
```

It opens the report dialog and asks visitors to sign in first. Don't show it on the user's own content.

The old `POST /api/v1/community/{community_id}/report` still works and follows the same rules. It will be removed once nothing uses it.

## 4. Private files

Licences, verification documents and uploaded resources are kept in private storage: the local
`private_uploads` folder in development, an S3-compatible bucket in production (`STORAGE_BACKEND=s3`).
They are never sent straight from an endpoint. An endpoint checks who is asking, then returns a link
that stops working after `PRIVATE_LINK_MINUTES` (10 by default, always between 5 and 15):

```json
{
  "url": "/api/v1/files/eyJhbGciOi.../licence.pdf",
  "expires_at": "2026-12-16T10:25:00Z",
  "file_name": "licence.pdf",
  "content_type": "application/pdf"
}
```

`url` is a path on the backend with local storage, and a full address straight to the bucket with S3.
Anyone holding the link can open it until it expires, so only hand one out after the access check.

In an endpoint:

```python
from dataclasses import asdict
from app.schemas.files import PrivateFileLink
from app.services.storage_service import get_private_storage, private_link

await get_private_storage().save("trial-documents/abc.pdf", data, "application/pdf")

@router.get("/{trial_id}/document", response_model=PrivateFileLink)
async def trial_document(...):
    # 1. check the person may see it, 2. then:
    link = await private_link("trial-documents/abc.pdf", file_name="protocol.pdf",
                              content_type="application/pdf")   # download=True to download it instead
    if link is None:
        raise HTTPException(status_code=404, detail="Document not found")
    return asdict(link)
```

On a page:

```tsx
import { downloadPrivateFile, openPrivateFile, privateLinkUrl } from '../lib/privateLinks';

await openPrivateFile(() => trialService.getDocumentLink(trialId));   // opens it in a new tab
downloadPrivateFile(link.url);                                         // a link made with download=True
<video src={privateLinkUrl(link.url)} />                               // ask again for a new link when it expires
```

Ask for a new link each time the file is opened; don't save links.

## Not in this contract yet

- The 9 user types and the audience worked out from them
- Organisation verification and conflicts of interest
- `request` and `message` reports
