
import asyncio
import httpx
from bs4 import BeautifulSoup, Comment
from urllib.parse import urlparse, urljoin, urldefrag
import re
import logging

logger = logging.getLogger("lorem_checker")

class LoremDetector:
    """
    Detects Lorem Ipsum and other placeholder content in HTML text.
    """
    # Common patterns for placeholder text
    PATTERNS = [
        r"lorem\s+ipsum",
        r"quis\s+nostrud",
        r"dolor\s+sit\s+amet",
        r"consectetur\s+adipiscing",
        r"sed\s+do\s+eiusmod",
        r"tempor\s+incididunt",
        r"labore\s+et\s+dolore",
        r"magna\s+aliqua",
        r"ut\s+enim\s+ad\s+minim",
        r"duis\s+aute\s+irure",
        r"placeholder\s+text",
        r"coming\s+soon"
    ]
    
    def __init__(self):
        self.regex = re.compile("|".join(self.PATTERNS), re.IGNORECASE)

    def check(self, html_content: str) -> tuple[bool, str | None]:
        """
        scans html content for patterns.
        Returns (found: bool, snippet: str|None)
        """
        if not html_content:
            return False, None

        soup = BeautifulSoup(html_content, "html.parser")
        
        # Remove invisible or non-content elements
        for element in soup(["script", "style", "meta", "noscript", "iframe", "svg"]):
            element.decompose()
            
        # Remove comments
        for comment in soup.find_all(string=lambda text: isinstance(text, Comment)):
            comment.extract()
            
        # Get visible text
        text = soup.get_text(separator=" ", strip=True)
        
        match = self.regex.search(text)
        if match:
            # Capture context
            start = max(0, match.start() - 30)
            end = min(len(text), match.end() + 30)
            snippet = text[start:end]
            # Clean up snippet
            snippet = snippet.replace("\n", " ")
            return True, f"...{snippet}..."
            
        return False, None

class SiteCrawler:
    """
    Crawls a website starting from a base URL, staying within the domain.
    """
    def __init__(self, base_url: str, max_pages: int = 500):
        self.base_url = base_url
        parsed = urlparse(base_url)
        self.domain = parsed.netloc
        self.scheme = parsed.scheme
        self.visited = set()
        self.queue = asyncio.Queue()
        self.max_pages = max_pages
        self.headers = {
            "User-Agent": "SiteRoutes-LoremChecker/1.0 (Staging Audit)"
        }
    
    def is_internal(self, url: str) -> bool:
        try:
            p = urlparse(url)
            # Handle relative URLs logic if passed full, but here we expect full URLs
            return p.netloc == self.domain
        except:
            return False

    def normalize(self, url: str) -> str:
        # Remove fragments
        url, _ = urldefrag(url)
        return url

    async def run(self, on_page_found):
        """
        Runs the crawl. 
        on_page_found: async callback function(url, status, content, error_msg)
        """
        # Initialize
        start_url = self.normalize(self.base_url)
        self.queue.put_nowait(start_url)
        
        # We need to track what we've queued to avoid duplicates in queue
        self.queued_urls = {start_url} 
        
        async with httpx.AsyncClient(headers=self.headers, verify=False, follow_redirects=True, timeout=15.0) as client:
            while not self.queue.empty():
                if self.max_pages != -1 and len(self.visited) >= self.max_pages:
                    break
                
                # Fetch batch of URLs concurrently to speed up?
                # For safety and "Performance & Safety" requirement, let's do customized concurrency.
                # But a simple loop is safer for now to avoid complexity, or semaphores.
                # Let's do a simple worker pool or just sequential for reliability if not specified "fast".
                # "Accuracy > speed". Sequential is fine or small batch.
                
                # Let's just do one by one to ensure logic is correct first.
                current_url = await self.queue.get()
                
                if current_url in self.visited:
                    continue
                
                self.visited.add(current_url)
                
                try:
                    response = await client.get(current_url)
                    content_type = response.headers.get("content-type", "").lower()
                    
                    # Store result
                    await on_page_found(current_url, response.status_code, response.text, None)
                    
                    # If HTML, extract links
                    if "text/html" in content_type and response.status_code < 400:
                        soup = BeautifulSoup(response.text, "html.parser")
                        for a in soup.find_all("a", href=True):
                            link = a['href']
                            full_url = urljoin(current_url, link)
                            full_url = self.normalize(full_url)
                            
                            if (self.is_internal(full_url) 
                                and full_url not in self.visited 
                                and full_url not in self.queued_urls
                                and full_url.startswith("http")):
                                
                                self.queued_urls.add(full_url)
                                self.queue.put_nowait(full_url)
                                
                except Exception as e:
                    await on_page_found(current_url, 0, None, str(e))
