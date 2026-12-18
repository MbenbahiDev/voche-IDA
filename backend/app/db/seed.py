import logging
import json
from datetime import datetime, date
from app.core.security import hash_password
from app.db.postgres import PostgresDB
from app.services.notification_service import NotificationService
from app.schemas.notification import NotificationType

logger = logging.getLogger(__name__)

async def seed_db(conn):
    """
    Seeds the database with initial data for:
    1. Users (Admin, HCP, Regular, Organization)
    2. Clinical Trials (5 examples)
    3. Communities (3 types)
    4. Clinical Observations (Samples)
    """
    logger.info("🌱 Seeding database with comprehensive test data...")
    
    # Common password hash
    pwd_raw = "Password123!"
    pwd_hash = hash_password(pwd_raw)

    # ------------------------------------------------------------------
    # 1. SEED USERS
    # ------------------------------------------------------------------
    # Profiles: 
    # - Admin (Platform Owner)
    # - HCP (Verified Doctor)
    # - Patient (Regular User)
    # - Organization Admin
    
    users_data = [
        {
            "key": "admin",
            "email": "admin@voche.com",
            "role": "other",
            "platform_role": "admin",
            "display_name": "AdminUser",
            "first_name": "System",
            "last_name": "Admin",
            "is_verified": True,
            "verification": {"status": "verified", "role": "admin"},
            "bio": "Platform Administrator"
        },
        {
            "key": "hcp",
            "email": "doctor@hospital.com",
            "role": "healthcare_professional",
            "display_name": "Dr. Smith",
            "first_name": "John",
            "last_name": "Smith",
            "is_verified": True,
            "verification": {
                "status": "approved",
                "licenseNumber": "MD554433",
                "institution": "General Hospital",
                "specialization": "Oncology"
            },
            "bio": "Oncologist with 10 years experience."
        },
        {
            "key": "patient",
            "email": "patient@example.com",
            "role": "patient",
            "display_name": "JaneDoe",
            "first_name": "Jane",
            "last_name": "Doe",
            "is_verified": False,
            "verification": {"status": "unverified"},
            "bio": "Patient advocate."
        },
        {
            "key": "caregiver",
            "email": "caregiver@example.com",
            "role": "caregiver",
            "display_name": "SamCare",
            "first_name": "Sam",
            "last_name": "Care",
            "is_verified": False,
            "verification": {"status": "unverified"},
            "bio": "Caring for a family member."
        },
        {
            "key": "org_member",
            "email": "org_admin@pharma.com",
            "role": "industry",
            "display_name": "PharmaRep",
            "first_name": "Robert",
            "last_name": "Pharma",
            "is_verified": True,
            "verification": {"status": "verified", "organization": "Global Pharma"},
            "bio": "Clinical trial coordinator."
        }
    ]

    user_ids = {} # Map email -> uuid

    for u in users_data:
        avatar_url = f"https://ui-avatars.com/api/?name={u['first_name']}+{u['last_name']}"
        
        uid = await conn.fetchval("""
            INSERT INTO users (
                email, password_hash, user_type, platform_role, display_name, first_name, last_name, 
                status, is_active, is_verified, profile_completed,
                notification_preferences, verification, avatar
            ) 
            VALUES (
                $1, $2, $3, $10, $4, $5, $6,
                'active', TRUE, $7, TRUE, 
                '{"emailAlerts": true, "pushNotifications": true, "frequency": "instant", "notificationTypes": {"trial_match": true, "trial_alert": true, "community_reply": true, "community_like": true, "event_reminder": true, "event_update": true, "org_request_update": true, "resource_update": true, "survey_available": true, "system_announcement": true}}'::jsonb,
                $8, $9
            )
            ON CONFLICT (email) DO UPDATE SET 
                user_type = EXCLUDED.user_type,
                platform_role = EXCLUDED.platform_role,
                is_verified = EXCLUDED.is_verified,
                verification = EXCLUDED.verification,
                avatar = EXCLUDED.avatar
            RETURNING id
        """, u["email"], pwd_hash, u["role"], u["display_name"], u["first_name"], u["last_name"], 
           u["is_verified"], json.dumps(u["verification"]), avatar_url, u.get("platform_role", "user"))
        
        user_ids[u["key"]] = uid
        
        # User Profile
        await conn.execute("""
            INSERT INTO user_profiles (user_id, bio, location)
            VALUES ($1, $2, 'New York, USA')
            ON CONFLICT (user_id) DO UPDATE SET bio = EXCLUDED.bio
        """, uid, u["bio"])

    # The demo doctor's license, already approved by the admin, so Doctor Tools shows it as verified
    await conn.execute("""
        INSERT INTO verifications (
            user_id, license_number, institution, country, specialization,
            status, reviewed_by, reviewed_at
        )
        SELECT $1::uuid, 'MD554433', 'General Hospital', 'USA', 'Oncology', 'approved', $2::uuid, NOW()
        WHERE NOT EXISTS (SELECT 1 FROM verifications WHERE user_id = $1::uuid)
    """, user_ids["hcp"], user_ids["admin"])

    logger.info("✅ Users seeded.")

    # ------------------------------------------------------------------
    # 2. SEED CLINICAL TRIALS
    # ------------------------------------------------------------------
    trials_data = [
        {
            "nct_id": "NCT00000001", 
            "title": "Breast Cancer Advanced Study", 
            "summary": "This is a phase 3 study evaluating the efficacy of a new therapeutic agent for advanced breast cancer patients.", 
            "disease_area": "Breast Cancer", 
            "phase": "Phase 3", 
            "status": "Recruiting", 
            "sponsor": "Global Health Pharma",
            "eligibility_criteria": "Inclusion: Female, Age 18-70, Histologically confirmed BC.\nExclusion: Prior chemotherapy within 30 days.",
            "eligibility_rules": {"min_age": 18, "max_age": 70, "gender": "female", "conditions": ["Breast Cancer"], "inclusion_list": ["Histologically confirmed breast cancer"], "exclusion_list": ["Chemotherapy within the last 30 days"]},
            "start_date": "2024-01-01",
            "estimated_completion": "2026-12-31",
            "enrollment": 150,
            "max_enrollment": 500,
            "contact": "contact@globalhealth.com",
            "metadata": {"tags": ["oncology", "women's health"]}
        },
        {
            "nct_id": "NCT00000002", 
            "title": "Type 2 Diabetes Insulin Trial", 
            "summary": "Research on new insulin delivery methods to improve glycemic control in Type 2 Diabetes.", 
            "disease_area": "Diabetes", 
            "phase": "Phase 2", 
            "status": "Active", 
            "sponsor": "BioMed Research",
            "eligibility_criteria": "Inclusion: Type 2 Diabetes diagnosis > 1 year.\nExclusion: Type 1 Diabetes.",
            "eligibility_rules": {"min_age": 18, "gender": "all", "conditions": ["Type 2 Diabetes"], "inclusion_list": ["Type 2 diabetes diagnosed more than 1 year ago"], "exclusion_list": ["Type 1 diabetes"]},
            "start_date": "2023-06-15",
            "estimated_completion": "2025-06-15",
            "enrollment": 80,
            "max_enrollment": 200,
            "contact": "trials@biomed.org",
            "metadata": {"tags": ["metabolic", "insulin"]}
        },
        {
            "nct_id": "NCT00000003", 
            "title": "Lung Cancer Early Detection", 
            "summary": "Analyzing the effectiveness of new screening protocols for early stage lung cancer detection.", 
            "disease_area": "Lung Cancer", 
            "phase": "Phase 1", 
            "status": "Recruiting", 
            "sponsor": "Oncology Institute",
            "eligibility_criteria": "Inclusion: Smokers/Ex-smokers, Age 40+.\nExclusion: Prior history of lung cancer.",
            "eligibility_rules": {"min_age": 40, "gender": "all", "conditions": ["Lung Cancer"], "inclusion_list": ["Current or former smoker"], "exclusion_list": ["Prior history of lung cancer"]},
            "start_date": "2024-03-01",
            "estimated_completion": "2025-03-01",
            "enrollment": 20,
            "max_enrollment": 100,
            "contact": "recruit@oncologyinst.org",
            "metadata": {"tags": ["oncology", "screening"]}
        },
        {
            "nct_id": "NCT00000004", 
            "title": "Alzheimer's Prevention Study", 
            "summary": "Longitudinal observational study on cognitive health and lifestyle factors preventing Alzheimer's.", 
            "disease_area": "Alzheimer's Disease", 
            "phase": "Phase 4", 
            "status": "Completed", 
            "sponsor": "Neuro Sciences",
            "eligibility_criteria": "Inclusion: Age 60+.\nExclusion: Diagnosed dementia.",
            "eligibility_rules": {"min_age": 60, "gender": "all", "conditions": ["Alzheimer's Disease"], "inclusion_list": [], "exclusion_list": ["Diagnosed dementia"]},
            "start_date": "2020-01-01",
            "estimated_completion": "2024-01-01",
            "enrollment": 1000,
            "max_enrollment": 1000,
            "contact": "info@neurosciences.com",
            "metadata": {"tags": ["neurology", "aging"]}
        },
        {
            "nct_id": "NCT00000005", 
            "title": "Cardiovascular Risk Reduction", 
            "summary": "Assessing statin efficacy in low-risk populations for long-term cardiovascular health.", 
            "disease_area": "Cardiology", 
            "phase": "Phase 3", 
            "status": "Suspended", 
            "sponsor": "Heart Group",
            "eligibility_criteria": "Inclusion: Age 45-65, Low LDL.\nExclusion: Previous cardiac event.",
            "eligibility_rules": {"min_age": 45, "max_age": 65, "gender": "all", "conditions": ["Cardiology"], "inclusion_list": ["Low LDL cholesterol"], "exclusion_list": ["Previous cardiac event"]},
            "start_date": "2022-09-01",
            "estimated_completion": "2026-09-01",
            "enrollment": 300,
            "max_enrollment": 2000,
            "contact": "study@heartgroup.org",
            "metadata": {"tags": ["cardiology", "prevention"]}
        }
    ]

    trial_ids = []
    
    for t in trials_data:
        tid = await conn.fetchval("""
            INSERT INTO clinical_trials (
                nct_id, title, summary, disease_area, phase, status, 
                sponsor, countries, eligibility_criteria, start_date, 
                estimated_completion, enrollment, max_enrollment, contact, metadata, eligibility_rules
            )
            VALUES ($1, $2, $3, $4, $5, $6, $7, '["USA", "France", "UK"]'::jsonb, $8, $9, $10, $11, $12, $13, $14, $15)
            ON CONFLICT (nct_id) DO UPDATE SET status = EXCLUDED.status
            RETURNING trial_id
        """, 
        t["nct_id"], t["title"], t["summary"], t["disease_area"], t["phase"], t["status"], 
        t["sponsor"], t["eligibility_criteria"], datetime.strptime(t["start_date"], "%Y-%m-%d").date(),
        datetime.strptime(t["estimated_completion"], "%Y-%m-%d").date(), t["enrollment"], t["max_enrollment"], 
        t["contact"], json.dumps(t["metadata"]), json.dumps(t["eligibility_rules"])
        )
        if tid:
            trial_ids.append(tid)

    # The demo doctor manages the first two trials (lifecycle controls on the HCP dashboard)
    if user_ids.get("hcp") and trial_ids:
        await conn.execute(
            "UPDATE clinical_trials SET managed_by_id = $1 WHERE trial_id = ANY($2::uuid[])",
            user_ids["hcp"], trial_ids[:2],
        )

    logger.info("✅ Clinical Trials seeded.")

    # ------------------------------------------------------------------
    # 3. SEED COMMUNITIES
    # ------------------------------------------------------------------
    communities_data = [
        {
            "name": "Breast Cancer Awareness",
            "description": "Support and discussion for breast cancer patients and survivors.",
            "type": "disease_specific",
            "moderation_level": "pre_moderated"
        },
        {
            "name": "General Wellness",
            "description": "Tips and tricks for staying healthy.",
            "type": "general",
            "moderation_level": "open"
        },
        {
            "name": "Oncology Professionals",
            "description": "Private group for oncologists and researchers.",
            "type": "hcp_only",
            "moderation_level": "restricted"
        }
    ]

    for c in communities_data:
        icon_url = f"https://ui-avatars.com/api/?name={c['name']}"
        await conn.execute("""
            INSERT INTO communities (name, description, type, moderation_level, icon)
            VALUES ($1, $2, $3, $4, $5)
            ON CONFLICT (name) DO NOTHING
        """, c["name"], c["description"], c["type"], c["moderation_level"], icon_url)

    logger.info("✅ Communities seeded.")

    # ------------------------------------------------------------------
    # 4. SEED CLINICAL OBSERVATIONS
    # ------------------------------------------------------------------
    # Using the HCP user and first trial
    if user_ids.get("hcp") and len(trial_ids) > 0:
        hcp_id = user_ids["hcp"]
        trial_id = trial_ids[0]

        observations = [
            {
                "severity": "medium",
                "summary": "Patient reported mild nausea after first dose.",
                "data": {"symptoms": ["nausea"], "duration": "2 days"}
            },
            {
                "severity": "low",
                "summary": "No significant side effects observed.",
                "data": {"status": "stable"}
            },
            {
                "severity": "critical",
                "summary": "Severe allergic reaction requiring intervention.",
                "data": {"symptoms": ["anaphylaxis"], "action_taken": "epinephrine"}
            }
        ]

        for obs in observations:
            await conn.execute("""
                INSERT INTO clinical_observations (
                    trial_id, doctor_id, severity_level, summary, feedback_data, flagged
                )
                VALUES ($1, $2, $3, $4, $5, $6)
            """, 
            trial_id, hcp_id, obs["severity"], obs["summary"], 
            json.dumps(obs["data"]), obs["severity"] == "critical"
            )
            
    logger.info("✅ Clinical Observations seeded.")
    # ------------------------------------------------------------------
    # 5. SEED RESOURCES, RATINGS & PROGRESS
    # ------------------------------------------------------------------
    resources_data = [
        {
            "title": "Understanding Clinical Trials",
            "type": "video",
            "category": "education",
            "description": "An introductory video on how clinical trials work.",
            "url": "https://example.com/video1.mp4",
            "language": "en",
            "duration": "12:30",
            "author": "VocheMedical Team",
            "tags": ["clinical", "trials", "beginner"],
            "published_date": "2024-01-01",
            "downloads": 12,
            "rating": 4.50,
            "featured": False,
            "requires_auth": False
        },
        {
            "title": "Patient Rights in Research",
            "type": "document",
            "category": "patient_rights",
            "description": "A comprehensive guide on patient rights during clinical studies.",
            "url": "https://example.com/doc1.pdf",
            "language": "en",
            "duration": "15 pages",
            "author": "Jane Doe",
            "tags": ["rights", "ethics"],
            "published_date": "2024-02-15",
            "downloads": 45,
            "rating": 4.80,
            "featured": True,
            "requires_auth": False
        },
        {
            "title": "Oncology Toolkit 2024",
            "type": "toolkit",
            "category": "tools",
            "description": "Tools and resources for oncology practitioners.",
            "url": "https://example.com/toolkit1.zip",
            "language": "en",
            "duration": "N/A",
            "author": "Dr. Smith",
            "tags": ["oncology", "tools", "hcp"],
            "published_date": "2024-03-10",
            "downloads": 89,
            "rating": 4.20,
            "featured": True,
            "requires_auth": True
        },
        {
            "title": "Managing Diabetes Daily",
            "type": "course",
            "category": "disease_management",
            "description": "Interactive course on daily habits for managing type 2 diabetes.",
            "url": "https://example.com/course1",
            "language": "es",
            "duration": "2 hours",
            "author": "BioMed Education",
            "tags": ["diabetes", "lifestyle", "spanish"],
            "published_date": "2024-04-05",
            "downloads": 150,
            "rating": 4.60,
            "featured": False,
            "requires_auth": True
        },
        {
            "title": "Alzheimer's Early Symptoms Guide",
            "type": "document",
            "category": "education",
            "description": "Checklist and guide on recognizing early signs of Alzheimer's.",
            "url": "https://example.com/doc2.pdf",
            "language": "en",
            "duration": "10 pages",
            "author": "Neuro Sciences",
            "tags": ["neurology", "aging"],
            "published_date": "2024-05-20",
            "downloads": 200,
            "rating": 4.90,
            "featured": True,
            "requires_auth": False
        }
    ]

    resource_ids = []
    for r in resources_data:
        rid = await conn.fetchval("""
            INSERT INTO resources (
                title, type, category, description, url, language, duration, author,
                tags, published_date, downloads, rating, featured, requires_auth
            ) VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10, $11, $12, $13, $14)
            RETURNING resource_id
        """,
        r["title"], r["type"], r["category"], r["description"], r["url"], r["language"],
        r["duration"], r["author"], json.dumps(r["tags"]), datetime.strptime(r["published_date"], "%Y-%m-%d").date(),
        r["downloads"], r["rating"], r["featured"], r["requires_auth"])
        resource_ids.append(rid)

    logger.info("✅ Resources seeded.")

    # Seed Ratings & Progress (using generated users and resources)
    if user_ids and resource_ids:
        patient_id = user_ids.get("patient")
        hcp_id = user_ids.get("hcp")

        # Ratings
        ratings_data = [
            (resource_ids[0], patient_id, 4, "Good intro video."),
            (resource_ids[1], patient_id, 5, "Very detailed and helpful."),
            (resource_ids[2], hcp_id, 4, "Useful tools for the clinic."),
            (resource_ids[3], patient_id, 5, "Great manageable course!"),
            (resource_ids[4], hcp_id, 5, "Excellent guide for patients.")
        ]
        
        for resource_id, user_id, rating, review in ratings_data:
            if user_id:
                await conn.execute("""
                    INSERT INTO resource_ratings (resource_id, user_id, rating, review)
                    VALUES ($1, $2, $3, $4)
                    ON CONFLICT (resource_id, user_id) DO NOTHING
                """, resource_id, user_id, rating, review)

        logger.info("✅ Resource Ratings seeded.")

        # Progress
        progress_data = [
            (resource_ids[0], patient_id, 100, "12:30"),
            (resource_ids[1], patient_id, 50, "Page 7"),
            (resource_ids[2], hcp_id, 100, "Completed"),
            (resource_ids[3], patient_id, 25, "Module 1"),
            (resource_ids[4], hcp_id, 80, "Page 8")
        ]

        for resource_id, user_id, progress, last_pos in progress_data:
            if user_id:
                await conn.execute("""
                    INSERT INTO resource_progress (resource_id, user_id, progress, last_position)
                    VALUES ($1, $2, $3, $4)
                    ON CONFLICT (resource_id, user_id) DO UPDATE SET 
                        progress = EXCLUDED.progress, 
                        last_position = EXCLUDED.last_position,
                        updated_at = NOW()
                """, resource_id, user_id, progress, last_pos)

        logger.info("✅ Resource Progress seeded.")

    # ------------------------------------------------------------------
    # 6. SEED ORGANIZATIONS AND WORKING GROUPS
    # ------------------------------------------------------------------
    logger.info("🌱 Seeding Organizations and Working Groups...")

    # Clear previous seeds for organizations related tables
    await conn.execute("DELETE FROM working_group_members")
    await conn.execute("DELETE FROM organization_members")
    await conn.execute("DELETE FROM working_groups")
    await conn.execute("DELETE FROM organizations")

    orgs_data = [
        {"name": "VocheResearch Institute", "type": "research_institution", "country": "USA", "description": "Leading research center for oncology.", "website": "https://voche-research.org", "email": "contact@voche-research.org", "membership_status": "verified"},
        {"name": "Global Health Pharma", "type": "corporate", "country": "UK", "description": "Global pharmaceutical company.", "website": "https://globalhealth.com", "email": "info@globalhealth.com", "membership_status": "partner"},
        {"name": "National Cancer Foundation", "type": "patient_group", "country": "Canada", "description": "Advocating for patient rights.", "website": "https://ncf.ca", "email": "advocacy@ncf.ca", "membership_status": "affiliated"},
        {"name": "Advanced Oncology Clinics", "type": "hospital", "country": "Germany", "description": "Top tier oncology hospital.", "website": "https://advancedoncology.de", "email": "contact@advancedoncology.de", "membership_status": "verified"},
        {"name": "Euro Data Consortium", "type": "research_institution", "country": "France", "description": "European data sharing consortium.", "website": "https://eurodata.eu", "email": "hello@eurodata.eu", "membership_status": "partner"},
    ]

    org_ids = []
    for o in orgs_data:
        oid = await conn.fetchval("""
            INSERT INTO organizations (org_id, org_name, org_type, country, description, website, contact_email, membership_status, member_count, verification_status)
            VALUES (gen_random_uuid(), $1, $2, $3, $4, $5, $6, $7, 0, CASE WHEN $7::varchar = 'verified' THEN 'verified' ELSE 'unverified' END)
            RETURNING org_id
        """, o["name"], o["type"], o["country"], o["description"], o["website"], o["email"], o["membership_status"])
        org_ids.append(oid)

    wg_data = [
        {"name": "Genomics Protocol", "org_idx": 0, "type": "research", "privacy": "public", "desc": "Public research group for genomics."},
        {"name": "Trial Compliance", "org_idx": 0, "type": "research", "privacy": "private", "desc": "Internal compliance review board."},
        {"name": "Patient Advisory Board", "org_idx": 1, "type": "patient_support", "privacy": "public", "desc": "Advisory board comprising patients and advocates."},
        {"name": "Data Standards", "org_idx": 2, "type": "research", "privacy": "private", "desc": "Developing data standards for clinical reporting."},
        {"name": "Clinical Innovations", "org_idx": 3, "type": "research", "privacy": "public", "desc": "Group focused on clinical innovations."},
    ]

    wg_ids = []
    for wg in wg_data:
        wgid = await conn.fetchval("""
            INSERT INTO working_groups (group_id, name, organization_id, type, privacy_level, description, member_count, is_active)
            VALUES (gen_random_uuid(), $1, $2, $3, $4, $5, 0, TRUE)
            RETURNING group_id
        """, wg["name"], org_ids[wg["org_idx"]], wg["type"], wg["privacy"], wg["desc"])
        wg_ids.append(wgid)

    # Org Members Seed (5 records)
    org_members = [
        (org_ids[0], user_ids.get("org_member"), 'admin', 'approved'),
        # The industry demo user also runs the (not yet verified) pharma company
        (org_ids[1], user_ids.get("org_member"), 'admin', 'approved'),
        (org_ids[0], user_ids.get("hcp"), 'member', 'approved'),
        (org_ids[0], user_ids.get("patient"), 'member', 'pending'),
        (org_ids[1], user_ids.get("admin"), 'admin', 'approved'),
        (org_ids[1], user_ids.get("patient"), 'member', 'pending'),
    ]

    for org_id, user_id, role, status in org_members:
        if user_id:
            await conn.execute("""
                INSERT INTO organization_members (id, org_id, user_id, role, status)
                VALUES (gen_random_uuid(), $1, $2, $3, $4)
            """, org_id, user_id, role, status)
            if status == 'approved':
                await conn.execute("UPDATE organizations SET member_count = member_count + 1 WHERE org_id = $1", org_id)

    # Working Group Members Seed (5 records)
    wg_members = [
        (wg_ids[0], user_ids.get("org_member"), 'admin', 'approved'),
        (wg_ids[0], user_ids.get("patient"), 'member', 'approved'),
        (wg_ids[1], user_ids.get("hcp"), 'member', 'pending'),
        (wg_ids[2], user_ids.get("admin"), 'admin', 'approved'),
        (wg_ids[3], user_ids.get("patient"), 'member', 'pending'),
    ]

    for wg_id, user_id, role, status in wg_members:
        if user_id:
            await conn.execute("""
                INSERT INTO working_group_members (id, group_id, user_id, role, status)
                VALUES (gen_random_uuid(), $1, $2, $3, $4)
            """, wg_id, user_id, role, status)
            if status == 'approved':
                await conn.execute("UPDATE working_groups SET member_count = member_count + 1 WHERE group_id = $1", wg_id)

    logger.info("✅ Organizations & Working Groups seeded.")
    
    # ------------------------------------------------------------------
    # 7. SEED EVENTS & REGISTRATIONS
    # ------------------------------------------------------------------
    logger.info("🌱 Seeding Events & Webinars...")
    
    from datetime import time, timedelta, timezone as tz_dt
    
    # Clear existing events
    await conn.execute("DELETE FROM event_registrations")
    await conn.execute("DELETE FROM events")

    tomorrow = date.today() + timedelta(days=1)
    next_week = date.today() + timedelta(days=7)
    last_week = date.today() - timedelta(days=7)
    next_month = date.today() + timedelta(days=30)
    
    # For registration deadline (timestamptz)
    future_deadline = datetime.now(tz_dt.utc) + timedelta(days=5)
    past_deadline = datetime.now(tz_dt.utc) - timedelta(days=1)

    events_data = [
        {
            "title": "Global TB Strategy Webinar",
            "description": "Deep dive into the 2024 WHO TB prevention roadmap.",
            "type": "webinar",
            "organizer": "WHO",
            "date": tomorrow,
            "time": time(14, 0),
            "timezone": "UTC",
            "location": "Virtual",
            "virtual_link": "https://zoom.us/tb-strategy",
            "max": 500,
            "deadline": future_deadline,
            "status": "upcoming",
            "tags": ["tb", "prevention", "who"]
        },
        {
            "title": "HIV Research Conference 2024",
            "description": "Annual gathering of top HIV researchers and patient advocates.",
            "type": "conference",
            "organizer": "UNAIDS",
            "date": next_week,
            "time": time(9, 0),
            "timezone": "CET",
            "location": "Geneva, Switzerland",
            "virtual_link": None,
            "max": 200,
            "deadline": future_deadline,
            "status": "upcoming",
            "tags": ["hiv", "research", "geneva"]
        },
        {
            "title": "Community Advocacy Training",
            "description": "Practical skills for local healthcare advocacy in LMICs.",
            "type": "training",
            "organizer": "MSF",
            "date": last_week,
            "time": time(10, 0),
            "timezone": "UTC",
            "location": "Virtual",
            "virtual_link": "https://meet.google.com/advocacy-training",
            "max": 50,
            "deadline": past_deadline,
            "status": "completed",
            "tags": ["advocacy", "msf", "training"]
        },
        {
            "title": "Clinical Policy Roundtable",
            "description": "Invite-only discussion on new clinical trial regulations.",
            "type": "roundtable",
            "organizer": "voche",
            "date": next_month,
            "time": time(16, 0),
            "timezone": "UTC",
            "location": "Virtual",
            "virtual_link": "https://teams.microsoft.com/roundtable",
            "max": 20,
            "deadline": past_deadline, # Testing deadline passed
            "status": "upcoming",
            "tags": ["policy", "regulations"]
        },
        {
            "title": "Pediatric Health Seminar",
            "description": "A seminar on newborn healthcare initiatives.",
            "type": "webinar",
            "organizer": "UNICEF",
            "date": next_week,
            "time": time(11, 0),
            "timezone": "EST",
            "location": "Virtual",
            "virtual_link": "https://zoom.us/pediatric-health",
            "max": 100,
            "deadline": future_deadline,
            "status": "cancelled",
            "tags": ["pediatrics", "unicef"]
        }
    ]

    event_ids = []
    for e in events_data:
        eid = await conn.fetchval("""
            INSERT INTO events (
                title, description, type, organizer, 
                event_date, event_time, timezone, location, virtual_link,
                participants, max_participants, registration_deadline,
                status, tags
            ) VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, 0, $10, $11, $12, $13)
            RETURNING event_id
        """, e["title"], e["description"], e["type"], e["organizer"], 
           e["date"], e["time"], e["timezone"], e["location"], e["virtual_link"],
           e["max"], e["deadline"], e["status"], json.dumps(e["tags"]))
        event_ids.append(eid)

    # Seed some registrations
    if user_ids and event_ids:
        patient_id = user_ids.get("patient")
        hcp_id = user_ids.get("hcp")
        org_id = user_ids.get("org_member")

        registrations = [
            (event_ids[0], patient_id), # Global TB - Patient
            (event_ids[0], hcp_id),     # Global TB - HCP
            (event_ids[1], hcp_id),     # HIV Conf - HCP
            (event_ids[2], patient_id), # Training - Patient
            (event_ids[2], org_id),     # Training - Org Member
        ]

        for ev_id, u_id in registrations:
            if u_id:
                await conn.execute("""
                    INSERT INTO event_registrations (event_id, user_id, status, registered_at)
                    VALUES ($1, $2, 'registered', NOW())
                    ON CONFLICT (event_id, user_id) DO NOTHING
                """, ev_id, u_id)
                
                # Increment participant count
                await conn.execute("""
                    UPDATE events SET participants = participants + 1
                    WHERE event_id = $1
                """, ev_id)

    logger.info("✅ Events & Registrations seeded.")
        
    # ------------------------------------------------------------------
    # 8. SEED SURVEYS
    # ------------------------------------------------------------------
    logger.info("🌱 Seeding Surveys...")
    
    # Clear existing surveys
    await conn.execute("DELETE FROM survey_completions")
    await conn.execute("DELETE FROM survey_responses")
    await conn.execute("DELETE FROM survey_questions")
    await conn.execute("DELETE FROM surveys")

    survey_id = await conn.fetchval("""
        INSERT INTO surveys (
            survey_id, title, description, consent_text, target_audience, 
            estimated_time, status, published_date
        ) VALUES (gen_random_uuid(), $1, $2, $3, $4, $5, $6, $7)
        RETURNING survey_id
    """, 
    "Patient Experience 2024", 
    "Help us improve care by sharing your recent hospital experience.",
    "I agree to participate in this survey and for my data to be used for research purposes.",
    json.dumps([]), 
    "10 mins", 
    "active",
    date.today())

    questions = [
        ("Overall, how satisfied were you with your care?", "scale", 1, True, None),
        ("Would you recommend our hospital to others?", "yes_no", 2, True, None),
        ("What could we have done better?", "open_text", 3, False, None),
        ("Which departments did you visit?", "multiple_choice", 4, True, json.dumps(["Oncology", "Cardiology", "ER", "General Medicine"]))
    ]

    q_ids = []
    for q_text, q_type, pos, req, opts in questions:
        q_ids.append(await conn.fetchval("""
            INSERT INTO survey_questions (question_id, survey_id, question_text, question_type, order_position, required, options)
            VALUES (gen_random_uuid(), $1, $2, $3, $4, $5, $6)
            RETURNING question_id
        """, survey_id, q_text, q_type, pos, req, opts))

    # Branching example: "no" on the recommend question asks what could be better, "yes" skips it.
    await conn.execute(
        "UPDATE survey_questions SET branching_rules = $2::jsonb WHERE question_id = $1",
        q_ids[1], json.dumps([
            {"condition": "equals", "value": "no", "next_question_id": str(q_ids[2])},
            {"condition": "equals", "value": "yes", "next_question_id": str(q_ids[3])},
        ]),
    )

    # Assignment example: Dr. Smith asks the demo patient to complete the survey within a week.
    if user_ids.get("patient"):
        await conn.execute("""
            INSERT INTO survey_assignments (survey_id, patient_user_id, assigned_by_id, due_date)
            VALUES ($1, $2, $3, NOW() + INTERVAL '7 days')
        """, survey_id, user_ids["patient"], user_ids.get("hcp"))

    logger.info("✅ Surveys seeded.")

    # ------------------------------------------------------------------
    # 9. SEED PLATFORM FEEDBACK
    # ------------------------------------------------------------------
    logger.info("🌱 Seeding Platform Feedback...")

    feedback_data = [
        {
            "user_role": "patient",
            "category": "platform",
            "message": "The platform is extremely intuitive! I love how easy it is to find clinical trials in my city.",
            "rating": 5,
        },
        {
            "user_role": "hcp",
            "category": "feature",
            "message": "It would be great to have a PDF export for clinical observations. It helps with patient records.",
            "rating": 4,
        },
        {
            "user_role": "patient",
            "category": "bug",
            "message": "The notification bell sometimes lags and doesn't update the count until I refresh.",
            "rating": 2,
        },
        {
            "user_role": "org_member",
            "category": "trial",
            "message": "The search filters for trials are great, but could use a date-range filter for estimated completion.",
            "rating": 4,
        },
        {
            "user_role": "patient",
            "category": "other",
            "message": "I really appreciate the multilingual support. Adding more African local languages would be amazing!",
            "rating": 5,
        },
        {
            "user_role": "admin",
            "category": "feature",
            "message": "The moderation queue needs bulk actions for handled flagged posts more efficiently.",
            "rating": 3,
        },
    ]

    for fb in feedback_data:
        uid = user_ids.get(fb["user_role"])
        if uid:
            await conn.execute("""
                INSERT INTO platform_feedback (user_id, category, message, rating)
                VALUES ($1, $2, $3, $4)
            """, uid, fb["category"], fb["message"], fb["rating"])

    logger.info("✅ Platform Feedback seeded.")

    # ------------------------------------------------------------------
    # 10. SEED ADMIN NOTIFICATIONS
    # ------------------------------------------------------------------
    if user_ids.get("admin"):
        admin_id = user_ids["admin"]
        notif_service = NotificationService(conn)
        
        logger.info("🌱 Seeding Admin Notifications (Preference Guarded)...")
        
        admin_notifs = [
            {
                "type": NotificationType.SYSTEM_ANNOUNCEMENT,
                "data": {"title": "Welcome Admin!", "message": "Your administrative dashboard is fully active.", "link": "/admin/dashboard"}
            },
            {
                "type": NotificationType.ORG_REQUEST_UPDATE,
                "data": {"org_name": "VocheResearch Institute", "status": "approved", "org_id": "8ca0327f-598d-4e94-9128-403487000f57"}
            },
            {
                "type": NotificationType.SYSTEM_ANNOUNCEMENT,
                "data": {"title": "Infrastructure Optimized", "message": "Database indexes and schema hardening completed successfully.", "link": "/docs/technical"}
            }
        ]
        
        for n in admin_notifs:
            # notify_user performs the mandatory preference check
            await notif_service.notify_user(
                user_id=str(admin_id),
                notif_type=n["type"],
                data=n["data"]
            )
            
        logger.info("✅ Admin Notifications seeded.")

    # ------------------------------------------------------------------
    # 11. SEED AI CHAT SAMPLE
    # ------------------------------------------------------------------
    if user_ids.get("patient"):
        conv_id = await conn.fetchval("""
            INSERT INTO chat_conversations (user_id, title, context_type)
            VALUES ($1, 'What is informed consent?', 'general')
            RETURNING id
        """, user_ids["patient"])
        await conn.executemany("""
            INSERT INTO chat_messages (conversation_id, sender_role, content)
            VALUES ($1, $2, $3)
        """, [
            (conv_id, "user", "What is informed consent in a clinical trial?"),
            (conv_id, "assistant", "Informed consent means you are told the purpose, risks and benefits of a trial before you choose to join, and you can leave at any time. This is general information, not medical advice."),
        ])
        logger.info("✅ AI chat sample seeded.")

    # ------------------------------------------------------------------
    # 12. SEED TRIAL REFERRAL (HCP -> patient)
    # ------------------------------------------------------------------
    if trial_ids and user_ids.get("hcp") and user_ids.get("patient"):
        await conn.execute("""
            INSERT INTO trial_referrals (trial_id, hcp_user_id, patient_user_id, clinical_notes, status)
            VALUES ($1, $2, $3, 'Patient may meet the age and diagnosis criteria. Please review.', 'sent')
        """, trial_ids[0], user_ids["hcp"], user_ids["patient"])
        logger.info("✅ Trial referral sample seeded.")

    # ------------------------------------------------------------------
    # 13. SEED REQUESTS (the marketplace)
    # ------------------------------------------------------------------
    # Two open Requests from the doctor (one with an answer), and a sponsored one from the
    # company rep waiting for the Security check, so the admin portal's Requests tab has work.
    if user_ids.get("hcp") and user_ids.get("admin"):
        from app.models.request_model import RequestModel

        requests_model = RequestModel(conn)
        samples = [
            {
                "author": "hcp", "status": "open", "type": "patient_input", "audience": "everyone",
                "title": "Patients to review a TB treatment leaflet",
                "description": "We are rewriting our TB treatment leaflet and need 2 people who have been treated for TB "
                               "to read it and tell us what is unclear. It takes about 30 minutes, online or on paper.",
                "offer": "A thank-you certificate and a summary of the changes we make.",
                "places": ["KE", "UG"], "needed": 2, "label": "verified_health_worker", "days_left": 21,
            },
            {
                "author": "hcp", "status": "open", "type": "mentoring", "audience": "everyone",
                "title": "Mentoring for young HIV advocates",
                "description": "Monthly one-hour mentoring calls for young people starting out in HIV advocacy, "
                               "for six months: planning a campaign, speaking to the media, working with clinics.",
                "offer": "Six one-hour calls and introductions to advocacy networks.",
                "places": ["EAST_AFRICA"], "needed": 3, "label": "verified_health_worker", "days_left": None,
            },
            {
                "author": "org_member", "status": "pending_security_check", "type": "participants", "audience": "patient",
                "title": "Caregivers for a 20-minute interview on vaccine reminders",
                "description": "We are testing text-message reminders for childhood vaccines and would like to interview "
                               "10 caregivers about what helps them keep appointments.",
                "offer": None, "amount": 20, "currency": "USD", "pay": "Paid by mobile money after the interview.",
                "places": ["NG", "GH"], "needed": 10, "label": "sponsored", "days_left": 30,
                "organisation": org_ids[1] if len(org_ids) > 1 else None, "sponsored": True,
            },
        ]
        request_ids = []
        for s in samples:
            if not user_ids.get(s["author"]):
                continue
            opened = s["status"] == "open"
            request_id = await conn.fetchval("""
                INSERT INTO requests (
                    request_type, title, description, target_audience, offer_summary, compensation_amount,
                    compensation_currency, compensation_details, participants_needed, is_sponsored, trust_label,
                    status, posted_by_user_id, organisation_id, security_reviewed_by, security_reviewed_at,
                    security_note, deadline_at, language, place_codes, submitted_at, opened_at, created_at
                ) VALUES (
                    $1, $2, $3, $4, $5, $6, $7, $8, $9, $10, $11, $12, $13, $14, $15,
                    CASE WHEN $15::uuid IS NULL THEN NULL ELSE NOW() - INTERVAL '2 days' END, $16,
                    CASE WHEN $17::int IS NULL THEN NULL ELSE NOW() + make_interval(days => $17::int) END,
                    'en', $18, NOW() - INTERVAL '3 days',
                    CASE WHEN $19 THEN NOW() - INTERVAL '2 days' END, NOW() - INTERVAL '3 days'
                ) RETURNING id
            """, s["type"], s["title"], s["description"], s["audience"], s.get("offer"), s.get("amount"),
                s.get("currency"), s.get("pay"), s["needed"], s.get("sponsored", False), s["label"], s["status"],
                user_ids[s["author"]], s.get("organisation"), user_ids["admin"] if opened else None,
                "Clear purpose and safe for patients." if opened else None, s["days_left"], s["places"], opened)
            request_ids.append(request_id)

            row = await requests_model.get(str(request_id))
            await requests_model.log_demand(row, "created", None, "draft")
            await requests_model.log_demand(row, "submitted", "draft", "pending_security_check")
            if opened:
                await requests_model.log_demand(row, "security_approved", "pending_security_check", "open")

        # The patient answers the TB leaflet Request
        if request_ids and user_ids.get("patient"):
            await conn.execute("""
                INSERT INTO request_responses (request_id, responder_user_id, pitch_text, availability)
                VALUES ($1, $2, $3, 'Weekday evenings')
            """, request_ids[0], user_ids["patient"],
                "I was treated for TB two years ago and found the old leaflet hard to follow. Happy to read the new one.")
            await conn.execute("UPDATE requests SET status = 'responses_received' WHERE id = $1", request_ids[0])
            row = await requests_model.get(str(request_ids[0]))
            await requests_model.log_demand(row, "response_submitted", "open", "open")
            await requests_model.log_demand(row, "first_response", "open", "responses_received")
        logger.info("✅ Requests seeded.")

        # ------------------------------------------------------------------
        # 14. SEED CONNECTIONS AND A CHAT (messaging)
        # ------------------------------------------------------------------
        # The doctor and the patient chat about the TB leaflet Request the patient answered;
        # the doctor and the caregiver are connected.
        from app.models.chat_model import ChatModel

        chats = ChatModel(conn)
        if request_ids and user_ids.get("patient"):
            channel_id = await chats.create_direct(user_ids["hcp"], user_ids["patient"], str(request_ids[0]))
            await chats.add_message(channel_id, user_ids["hcp"],
                                    "Thank you for answering. Could you tell me which parts of the old leaflet were hardest to follow?")
            await chats.add_message(channel_id, user_ids["patient"],
                                    "The dosing table and the side-effects section. I can read the new version this week.")
            await chats.mark_read(channel_id, user_ids["hcp"])
        if user_ids.get("caregiver"):
            await conn.execute("""
                INSERT INTO user_connections (requester_id, addressee_id, status, responded_at)
                VALUES ($1, $2, 'accepted', NOW())
            """, user_ids["caregiver"], user_ids["hcp"])
        logger.info("✅ Connections and a sample chat seeded.")

    # ------------------------------------------------------------------
    # 15. SEED FLAGS AND REPORTS (the VOCHE Team / Security portal)
    # ------------------------------------------------------------------
    # A post the automatic checks flag as a possible side effect, still to be passed on, and a
    # member's report already passed on to legal, so every part of the portal has an example.
    wellness_id = await conn.fetchval("SELECT community_id FROM communities WHERE name = 'General Wellness'")
    if wellness_id and all(user_ids.get(k) for k in ("admin", "hcp", "patient", "caregiver")):
        from app.models.community_model import CommunityModel
        from app.services.moderation_service import ModerationService

        community = CommunityModel(conn)
        await community.create_post(str(user_ids["patient"]), {
            "community_id": str(wellness_id), "title": "First weeks on a new treatment",
            "content": "Since starting the new tablets I got a rash on my arms. Did this happen to anyone else?",
        })
        tips = await community.create_post(str(user_ids["caregiver"]), {
            "community_id": str(wellness_id), "title": "What helped us at home",
            "content": "We stopped the evening tablets for a week and my father slept much better.",
        })
        moderation = ModerationService(conn)
        report = await moderation.report(
            reporter_id=str(user_ids["hcp"]), target_type="post", target_id=str(tips["post_id"]),
            reason="medical_advice", description="Readers could take this as advice to stop a treatment.",
        )
        await moderation.mark_escalation_sent(
            str(report["report_id"]), {"id": user_ids["admin"], "platform_role": "admin"},
            "Sample entry: sent to the legal contact, ref LEGAL-001",
        )
        logger.info("✅ Sample flags and reports seeded.")

    logger.info("🌱 Database seeding complete.")
