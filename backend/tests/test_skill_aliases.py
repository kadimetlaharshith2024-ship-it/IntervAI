"""
Tests for skill aliases functionality.

Tests cover:
1. Path resolution relative to package (not working directory)
2. Error handling for missing/malformed YAML files
3. TypeScript/JavaScript kept distinct
4. Single-letter skills (C, R, Go) protected from partial matches
5. Unknown skills fall through unchanged
6. Common resume skill aliases work correctly
"""
import pytest
import os
import tempfile
import yaml
from pathlib import Path
from unittest.mock import patch

from app.services.question_bank_service import QuestionBankService
from app.services.skill_discovery_service import SkillDiscoveryService


class TestSkillAliasesPathResolution:
    """Tests for path resolution relative to package file."""
    
    def test_question_bank_service_loads_aliases(self):
        """Test that QuestionBankService loads aliases from package-relative path."""
        service = QuestionBankService()
        aliases = service._alias_index
        
        # Should have loaded aliases
        assert len(aliases) > 0
        
        # Check some known aliases
        assert aliases.get('java') is not None
        assert aliases.get('python') is not None
        assert aliases.get('js') is not None
        assert aliases.get('ts') is not None
        
        print("✅ test_question_bank_service_loads_aliases PASSED")
    
    def test_skill_discovery_service_loads_aliases(self):
        """Test that SkillDiscoveryService loads aliases from package-relative path."""
        service = SkillDiscoveryService()
        aliases = service._alias_index
        
        # Should have loaded aliases
        assert len(aliases) > 0
        
        # Check some known aliases
        assert aliases.get('java') is not None
        assert aliases.get('python') is not None
        assert aliases.get('js') is not None
        assert aliases.get('ts') is not None
        
        print("✅ test_skill_discovery_service_loads_aliases PASSED")
    
    def test_path_resolution_from_different_working_directory(self, tmp_path):
        """Test that aliases load correctly from different working directories."""
        # Change to a temp directory
        original_cwd = os.getcwd()
        try:
            os.chdir(tmp_path)
            
            # Services should still load aliases correctly
            service1 = QuestionBankService()
            service2 = SkillDiscoveryService()
            
            assert len(service1._alias_index) > 0
            assert len(service2._alias_index) > 0
            
            # Normalize should work
            assert service1.normalize_skill('python') == 'Python'
            assert service2.normalize_skill('js') == 'JavaScript'
            
            print("✅ test_path_resolution_from_different_working_directory PASSED")
        finally:
            os.chdir(original_cwd)


class TestSkillAliasesErrorHandling:
    """Tests for error handling with missing/malformed YAML files."""
    
    def test_missing_file_raises_clear_error(self, tmp_path):
        """Test that _load_fallback_aliases raises FileNotFoundError when YAML is missing."""
        missing_path = tmp_path / "missing_alias_index.yaml"
        
        with patch('app.services.question_bank_service.SKILL_ALIASES_PATH', missing_path):
            service = QuestionBankService()
            with pytest.raises(FileNotFoundError) as exc_info:
                service._load_fallback_aliases()
            
            assert "not found" in str(exc_info.value).lower()
            print("✅ test_missing_file_raises_clear_error PASSED")
    
    def test_malformed_yaml_raises_clear_error(self, tmp_path):
        """Test that malformed YAML raises YAMLError."""
        malformed_path = tmp_path / "malformed.yaml"
        malformed_path.write_text("invalid: yaml: [unclosed")
        
        with patch('app.services.question_bank_service.SKILL_ALIASES_PATH', malformed_path):
            with pytest.raises(yaml.YAMLError) as exc_info:
                QuestionBankService()
            
            assert "parse" in str(exc_info.value).lower() or "yaml" in str(exc_info.value).lower()
            print("✅ test_malformed_yaml_raises_clear_error PASSED")
    
    def test_invalid_structure_raises_clear_error(self, tmp_path):
        """Test that YAML without 'skill_aliases' key raises ValueError."""
        invalid_path = tmp_path / "invalid.yaml"
        invalid_path.write_text("other_key: value")
        
        with patch('app.services.question_bank_service.SKILL_ALIASES_PATH', invalid_path):
            with pytest.raises(ValueError) as exc_info:
                QuestionBankService()
            
            assert "skill_aliases" in str(exc_info.value).lower()
            print("✅ test_invalid_structure_raises_clear_error PASSED")
    
    def test_non_dict_alias_index_raises_error(self, tmp_path):
        """Test that 'skill_aliases' as non-dict raises ValueError."""
        invalid_path = tmp_path / "invalid.yaml"
        invalid_path.write_text("skill_aliases: 'not a dict'")
        
        with patch('app.services.question_bank_service.SKILL_ALIASES_PATH', invalid_path):
            with pytest.raises(ValueError) as exc_info:
                QuestionBankService()
            
            assert "dictionary" in str(exc_info.value).lower()
            print("✅ test_non_dict_alias_index_raises_error PASSED")
    
    def test_alias_list_as_non_list_raises_error(self, tmp_path):
        """Test that alias value as non-list raises ValueError."""
        invalid_path = tmp_path / "invalid.yaml"
        invalid_path.write_text("skill_aliases:\n  Python: 'not a list'")
        
        with patch('app.services.question_bank_service.SKILL_ALIASES_PATH', invalid_path):
            with pytest.raises(ValueError) as exc_info:
                QuestionBankService()
            
            assert "list" in str(exc_info.value).lower()
            print("✅ test_alias_list_as_non_list_raises_error PASSED")
    
    def test_non_string_alias_raises_error(self, tmp_path):
        """Test that non-string alias raises ValueError."""
        invalid_path = tmp_path / "invalid.yaml"
        invalid_path.write_text("skill_aliases:\n  Python: [123]")
        
        with patch('app.services.question_bank_service.SKILL_ALIASES_PATH', invalid_path):
            with pytest.raises(ValueError) as exc_info:
                QuestionBankService()
            
            assert "string" in str(exc_info.value).lower()
            print("✅ test_non_string_alias_raises_error PASSED")


class TestSkillAliasesTypeScriptJavaScript:
    """Tests that TypeScript and JavaScript are kept distinct."""
    
    def test_typescript_and_javascript_distinct(self):
        """Test that TypeScript and JavaScript are separate canonical skills."""
        service = QuestionBankService()
        
        # TypeScript aliases should map to TypeScript
        assert service.normalize_skill('typescript') == 'TypeScript'
        assert service.normalize_skill('ts') == 'TypeScript'
        assert service.normalize_skill('tsx') == 'TypeScript'
        
        # JavaScript aliases should map to JavaScript
        assert service.normalize_skill('javascript') == 'JavaScript'
        assert service.normalize_skill('js') == 'JavaScript'
        assert service.normalize_skill('ecmascript') == 'JavaScript'
        assert service.normalize_skill('es6') == 'JavaScript'
        assert service.normalize_skill('nodejs') == 'Node.js'  # Node.js is separate from JavaScript
        
        # They should NOT map to each other
        assert service.normalize_skill('typescript') != 'JavaScript'
        assert service.normalize_skill('javascript') != 'TypeScript'
        
        print("✅ test_typescript_and_javascript_distinct PASSED")
    
    def test_skill_discovery_also_distinguishes(self):
        """Test that SkillDiscoveryService also keeps them distinct."""
        service = SkillDiscoveryService()
        
        assert service.normalize_skill('typescript') == 'TypeScript'
        assert service.normalize_skill('javascript') == 'JavaScript'
        assert service.normalize_skill('ts') == 'TypeScript'
        assert service.normalize_skill('js') == 'JavaScript'
        
        print("✅ test_skill_discovery_also_distinguishes PASSED")


class TestSkillAliasesNodeJsSeparation:
    """Tests that Node.js is kept separate from JavaScript."""
    
    def test_nodejs_separate_from_javascript(self):
        """Test that Node.js and JavaScript are separate canonical skills."""
        service = QuestionBankService()
        
        # Node.js aliases should map to Node.js
        assert service.normalize_skill('node.js') == 'Node.js'
        assert service.normalize_skill('nodejs') == 'Node.js'
        assert service.normalize_skill('node') == 'Node.js'
        
        # JavaScript aliases should map to JavaScript
        assert service.normalize_skill('javascript') == 'JavaScript'
        assert service.normalize_skill('js') == 'JavaScript'
        assert service.normalize_skill('ecmascript') == 'JavaScript'
        assert service.normalize_skill('es6') == 'JavaScript'
        
        # They should NOT map to each other
        assert service.normalize_skill('node.js') != 'JavaScript'
        assert service.normalize_skill('javascript') != 'Node.js'
        
        print("✅ test_nodejs_separate_from_javascript PASSED")
    
    def test_nodejs_skill_discovery_separate(self):
        """Test that SkillDiscoveryService also keeps Node.js separate."""
        service = SkillDiscoveryService()
        
        assert service.normalize_skill('node.js') == 'Node.js'
        assert service.normalize_skill('nodejs') == 'Node.js'
        assert service.normalize_skill('javascript') == 'JavaScript'
        assert service.normalize_skill('js') == 'JavaScript'
        
        print("✅ test_nodejs_skill_discovery_separate PASSED")


class TestSkillAliasesSingleLetterProtection:
    """Tests that single-letter skills are protected from partial matches."""
    
    def test_c_protected_from_partial_match(self):
        """Test that 'C' doesn't match inside other words."""
        service = QuestionBankService()
        
        # 'c' alone should map to 'C'
        assert service.normalize_skill('c') == 'C'
        
        # 'c++' should map to 'C++' (not 'C')
        assert service.normalize_skill('c++') == 'C++'
        
        # 'c#' should map to 'C#'
        assert service.normalize_skill('c#') == 'C#'
        
        # 'react' should NOT become 'C'
        assert service.normalize_skill('react') != 'C'
        
        print("✅ test_c_protected_from_partial_match PASSED")
    
    def test_r_protected_from_partial_match(self):
        """Test that 'R' doesn't match inside other words."""
        service = QuestionBankService()
        
        # 'r' alone should map to 'R'
        assert service.normalize_skill('r') == 'R'
        
        # 'rust' should NOT become 'R'
        assert service.normalize_skill('rust') != 'R'
        assert service.normalize_skill('rust') == 'Rust'
        
        # 'ruby' should NOT become 'R'
        assert service.normalize_skill('ruby') != 'R'
        
        print("✅ test_r_protected_from_partial_match PASSED")
    
    def test_go_protected_from_partial_match(self):
        """Test that 'Go' doesn't match inside other words."""
        service = QuestionBankService()
        
        # 'go' alone should map to 'Go'
        assert service.normalize_skill('go') == 'Go'
        assert service.normalize_skill('golang') == 'Go'
        
        # 'gossip' should NOT become 'Go'
        assert service.normalize_skill('gossip') != 'Go'
        
        print("✅ test_go_protected_from_partial_match PASSED")


class TestSkillAliasesUnknownFallback:
    """Tests that unknown skills fall through unchanged."""
    
    def test_unknown_skill_falls_through(self):
        """Test that unknown skills are returned as-is."""
        service = QuestionBankService()
        
        # Completely unknown skill
        result = service.normalize_skill('SomeRandomSkillXYZ')
        assert result == 'SomeRandomSkillXYZ'
        
        # Case preserved for unknown skills
        result = service.normalize_skill('UNKNOWN_SKILL')
        assert result == 'UNKNOWN_SKILL'
        
        print("✅ test_unknown_skill_falls_through PASSED")
    
    def test_case_insensitive_matching(self):
        """Test that matching is case-insensitive."""
        service = QuestionBankService()
        
        assert service.normalize_skill('PYTHON') == 'Python'
        assert service.normalize_skill('Python') == 'Python'
        assert service.normalize_skill('python') == 'Python'
        assert service.normalize_skill('PyThOn') == 'Python'
        
        print("✅ test_case_insensitive_matching PASSED")


class TestSkillAliasesCommonResumeSkills:
    """Tests that common resume skill variations are handled."""
    
    def test_java_aliases(self):
        """Test Java aliases from resumes."""
        service = QuestionBankService()
        
        assert service.normalize_skill('java') == 'Java'
        assert service.normalize_skill('JAVA') == 'Java'
        assert service.normalize_skill('Java 8') == 'Java'
        assert service.normalize_skill('Java 11') == 'Java'
        assert service.normalize_skill('Java 17') == 'Java'
        assert service.normalize_skill('core java') == 'Java'
        
        print("✅ test_java_aliases PASSED")
    
    def test_python_aliases(self):
        """Test Python aliases from resumes."""
        service = QuestionBankService()
        
        assert service.normalize_skill('python') == 'Python'
        assert service.normalize_skill('PYTHON') == 'Python'
        assert service.normalize_skill('python3') == 'Python'
        assert service.normalize_skill('py') == 'Python'
        
        print("✅ test_python_aliases PASSED")
    
    def test_javascript_aliases(self):
        """Test JavaScript/TypeScript aliases from resumes."""
        service = QuestionBankService()
        
        # JavaScript
        assert service.normalize_skill('javascript') == 'JavaScript'
        assert service.normalize_skill('js') == 'JavaScript'
        assert service.normalize_skill('ecmascript') == 'JavaScript'
        assert service.normalize_skill('es6') == 'JavaScript'
        assert service.normalize_skill('nodejs') == 'Node.js'  # Node.js is separate canonical skill
        
        # TypeScript
        assert service.normalize_skill('typescript') == 'TypeScript'
        assert service.normalize_skill('ts') == 'TypeScript'
        assert service.normalize_skill('tsx') == 'TypeScript'
        
        print("✅ test_javascript_aliases PASSED")
    
    def test_react_aliases(self):
        """Test React aliases from resumes."""
        service = QuestionBankService()
        
        assert service.normalize_skill('react') == 'React'
        assert service.normalize_skill('reactjs') == 'React'
        assert service.normalize_skill('react.js') == 'React'
        assert service.normalize_skill('reactnative') == 'React'
        assert service.normalize_skill('react native') == 'React'
        
        print("✅ test_react_aliases PASSED")
    
    def test_spring_boot_aliases(self):
        """Test Spring Boot aliases from resumes."""
        service = QuestionBankService()
        
        assert service.normalize_skill('spring boot') == 'Spring'
        assert service.normalize_skill('springboot') == 'Spring'
        assert service.normalize_skill('spring') == 'Spring'
        assert service.normalize_skill('spring mvc') == 'Spring'
        assert service.normalize_skill('spring cloud') == 'Spring'
        assert service.normalize_skill('spring security') == 'Spring'
        
        print("✅ test_spring_boot_aliases PASSED")
    
    def test_sql_aliases(self):
        """Test SQL/database aliases from resumes."""
        service = QuestionBankService()
        
        assert service.normalize_skill('sql') == 'SQL'
        assert service.normalize_skill('postgresql') == 'PostgreSQL'
        assert service.normalize_skill('postgres') == 'PostgreSQL'
        assert service.normalize_skill('mysql') == 'MySQL'
        assert service.normalize_skill('mongodb') == 'MongoDB'
        assert service.normalize_skill('redis') == 'Redis'
        
        print("✅ test_sql_aliases PASSED")
    
    def test_cloud_aliases(self):
        """Test cloud provider aliases from resumes."""
        service = QuestionBankService()
        
        assert service.normalize_skill('aws') == 'AWS'
        assert service.normalize_skill('amazon web services') == 'AWS'
        assert service.normalize_skill('gcp') == 'GCP'
        assert service.normalize_skill('google cloud') == 'GCP'
        assert service.normalize_skill('azure') == 'Azure'
        
        print("✅ test_cloud_aliases PASSED")
    
    def test_devops_aliases(self):
        """Test DevOps/tool aliases from resumes."""
        service = QuestionBankService()
        
        assert service.normalize_skill('docker') == 'Docker'
        assert service.normalize_skill('kubernetes') == 'Kubernetes'
        assert service.normalize_skill('k8s') == 'Kubernetes'
        assert service.normalize_skill('terraform') == 'Terraform'
        assert service.normalize_skill('ansible') == 'Ansible'
        assert service.normalize_skill('jenkins') == 'Jenkins'
        assert service.normalize_skill('gitlab ci') == 'GitLab CI'
        assert service.normalize_skill('github actions') == 'GitHub Actions'
        
        print("✅ test_devops_aliases PASSED")


if __name__ == "__main__":
    pytest.main([__file__, "-v"])